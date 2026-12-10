"""Read / validate / write ``ozek.yml`` for the web UI (with timestamped backups)."""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any, Optional

from ..config import (
    PRESET_KEYS,
    OzekConfig,
    bundled_example_path,
    config_search_paths,
    load_config,
    user_config_path,
)
from ..profiles import PROFILE_ALIASES, PROFILES

BACKUP_DIR = ".ozek-backups"
KEEP_BACKUPS = 30
REASONING = ("low", "medium", "high", "off")
TOP_LEVEL_KEYS = frozenset(
    {"default_profile", "default_model", "max_context_tokens", "server", "presets", "models_dir"}
)


def models_dir_for(cfg: OzekConfig) -> Path:
    """``models_dir`` from config (relative → config file folder), else ``~/Models``."""
    raw = cfg.raw.get("models_dir")
    if raw:
        p = Path(str(raw)).expanduser()
        if not p.is_absolute():
            base = cfg.path.parent if cfg.path else Path.cwd()
            p = (base / p).resolve()
        return p
    env = os.environ.get("OZEK_MODELS_DIR")
    if env:
        return Path(env).expanduser()
    return Path.home() / "Models"


def is_example(path: Optional[Path]) -> bool:
    if path is None:
        return True
    try:
        return path.resolve() == bundled_example_path().resolve() or path.name.endswith(".example.yml")
    except OSError:
        return False


def writable_path(cfg: OzekConfig) -> Path:
    """Where saves go: the active file, or ``~/.config/ozek/ozek.yml`` when running on the
    bundled example (so the config doesn't depend on the folder the server started in)."""
    if cfg.path is not None and not is_example(cfg.path):
        return cfg.path
    return user_config_path()


# ----- validation ---------------------------------------------------------

def _check_number(errors: list[str], where: str, key: str, v: Any, *, lo=None, hi=None, integer=False) -> None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        errors.append(f"{where}.{key}: must be a number")
        return
    if integer and not float(v).is_integer():
        errors.append(f"{where}.{key}: must be an integer")
    if lo is not None and v < lo:
        errors.append(f"{where}.{key}: must be ≥ {lo}")
    if hi is not None and v > hi:
        errors.append(f"{where}.{key}: must be ≤ {hi}")


def validate_preset(name: str, body: Any) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    where = f"presets.{name}"
    if not isinstance(body, dict):
        return [f"{where}: must be a mapping"], []
    for key, v in body.items():
        if key not in PRESET_KEYS:
            warnings.append(f"{where}.{key}: unknown key (ignored by Ozek)")
            continue
        if v is None:
            continue
        if key in ("model", "profile", "system"):
            if not isinstance(v, str):
                errors.append(f"{where}.{key}: must be a string")
        elif key == "max_tokens":
            _check_number(errors, where, key, v, lo=1, integer=True)
        elif key == "max_context_tokens":
            _check_number(errors, where, key, v, lo=256, integer=True)
        elif key == "temperature":
            _check_number(errors, where, key, v, lo=0, hi=5)
        elif key in ("top_p", "min_p"):
            _check_number(errors, where, key, v, lo=0, hi=1)
        elif key == "top_k":
            _check_number(errors, where, key, v, lo=0, integer=True)
        elif key == "repetition_penalty":
            _check_number(errors, where, key, v, lo=0.5, hi=3)
        elif key == "timeout_s":
            _check_number(errors, where, key, v, lo=0.1)
        elif key in ("seed", "json_retries"):
            _check_number(errors, where, key, v, lo=0, integer=True)
        elif key in ("think", "final_only", "stop_after_final"):
            if not isinstance(v, bool):
                errors.append(f"{where}.{key}: must be true/false")
        elif key == "reasoning_effort":
            if str(v).lower() not in REASONING:
                errors.append(f"{where}.{key}: one of {', '.join(REASONING)}")
        elif key == "response_format":
            ok = (isinstance(v, str) and v.lower() in ("text", "json")) or isinstance(v, dict)
            if not ok:
                errors.append(f"{where}.{key}: text | json | OpenAI-style object")
        elif key == "stop":
            if not (isinstance(v, str) or (isinstance(v, list) and all(isinstance(s, str) for s in v))):
                errors.append(f"{where}.{key}: string or list of strings")
        elif key == "schema":
            if not isinstance(v, (dict, str)):
                errors.append(f"{where}.{key}: JSON schema mapping")
    if body.get("profile"):
        p = str(body["profile"]).lower()
        if p not in PROFILES and p not in PROFILE_ALIASES:
            errors.append(f"{where}.profile: unknown profile {body['profile']!r}")
    if body.get("model") and isinstance(body["model"], str):
        m = body["model"]
        if m.startswith(("/", "~", ".")) and not Path(m).expanduser().exists():
            warnings.append(f"{where}.model: local path does not exist: {m}")
    return errors, warnings


def validate(data: Any) -> dict[str, list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    if data is None:
        data = {}
    if not isinstance(data, dict):
        return {"errors": ["config root must be a mapping"], "warnings": []}
    for key in data:
        if key not in TOP_LEVEL_KEYS:
            warnings.append(f"{key}: unknown top-level key")
    dp = data.get("default_profile")
    if dp and str(dp).lower() not in PROFILES and str(dp).lower() not in PROFILE_ALIASES:
        errors.append(f"default_profile: unknown profile {dp!r}")
    if data.get("max_context_tokens") not in (None, ""):
        _check_number(errors, "", "max_context_tokens", data["max_context_tokens"], lo=256, integer=True)
    server = data.get("server")
    if server is not None:
        if not isinstance(server, dict):
            errors.append("server: must be a mapping")
        elif server.get("port") is not None:
            _check_number(errors, "server", "port", server["port"], lo=1, hi=65535, integer=True)
    presets = data.get("presets")
    if presets is not None:
        if not isinstance(presets, dict):
            errors.append("presets: must be a mapping")
        else:
            for name, body in presets.items():
                e, w = validate_preset(str(name), body)
                errors += e
                warnings += w
    return {"errors": errors, "warnings": warnings}


# ----- YAML I/O -----------------------------------------------------------

def _yaml():
    import yaml

    return yaml


def parse_text(text: str) -> dict[str, Any]:
    yaml = _yaml()
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise ValueError(f"YAML syntax error: {e}") from e
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ValueError("config root must be a mapping")
    return data


def dump_yaml(data: dict[str, Any], header: str = "") -> str:
    yaml = _yaml()

    class Dumper(yaml.SafeDumper):
        pass

    def str_repr(dumper, s: str):
        style = None
        if "\n" in s.strip():
            style = "|"  # multi-line prose (system prompts)
        elif any(c in s for c in "\n\r\t") or s != s.strip():
            style = '"'  # escapes such as stop: ["\n\n"]
        return dumper.represent_scalar("tag:yaml.org,2002:str", s, style=style)

    def list_repr(dumper, seq: list):
        scalar_only = all(not isinstance(x, (dict, list)) for x in seq)
        return dumper.represent_sequence("tag:yaml.org,2002:seq", seq, flow_style=scalar_only)

    Dumper.add_representer(str, str_repr)
    Dumper.add_representer(list, list_repr)
    body = yaml.dump(
        data,
        Dumper=Dumper,
        sort_keys=False,
        allow_unicode=True,
        default_flow_style=False,
        width=100,
    )
    # Blank line between top-level sections and presets for readability.
    out: list[str] = []
    in_presets = False
    for line in body.splitlines():
        is_top = bool(line) and not line[0].isspace()
        is_preset_entry = in_presets and line.startswith("  ") and not line[2].isspace()
        if is_top:
            if out and (line.endswith(":") or out[-1].startswith(" ")):
                out.append("")
            in_presets = line.startswith("presets:")
        elif is_preset_entry and not out[-1].startswith("presets:"):
            out.append("")
        out.append(line)
    text = "\n".join(out) + "\n"
    return (header.rstrip("\n") + "\n\n" + text) if header.strip() else text


def leading_comments(text: str) -> str:
    out = []
    for line in text.splitlines():
        if line.startswith("#") or not line.strip():
            out.append(line)
        else:
            break
    return "\n".join(out).strip("\n")


class ConfigStore:
    def __init__(self, cfg: OzekConfig) -> None:
        self.cfg = cfg

    @property
    def path(self) -> Path:
        return writable_path(self.cfg)

    def read(self) -> dict[str, Any]:
        active = self.cfg.path
        text = ""
        if active is not None and active.is_file():
            text = active.read_text(encoding="utf-8")
        return {
            "active_path": str(active) if active else None,
            "write_path": str(self.path),
            "is_example": is_example(active),
            "text": text,
            "data": self.cfg.raw,
            "models_dir": str(models_dir_for(self.cfg)),
            "search_paths": [
                {"path": str(p), "exists": p.is_file()} for p in config_search_paths()
            ],
            "validation": validate(self.cfg.raw),
        }

    def _backup(self, target: Path) -> Optional[Path]:
        if not target.is_file():
            return None
        bdir = target.parent / BACKUP_DIR
        bdir.mkdir(exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        dest = bdir / f"{target.stem}.{stamp}{target.suffix}"
        n = 1
        while dest.exists():
            dest = bdir / f"{target.stem}.{stamp}-{n}{target.suffix}"
            n += 1
        dest.write_text(target.read_text(encoding="utf-8"), encoding="utf-8")
        backups = sorted(bdir.glob(f"{target.stem}.*{target.suffix}"))
        for old in backups[:-KEEP_BACKUPS]:
            old.unlink(missing_ok=True)
        return dest

    def save_text(self, text: str) -> OzekConfig:
        data = parse_text(text)
        result = validate(data)
        if result["errors"]:
            raise ValueError("; ".join(result["errors"]))
        target = self.path
        target.parent.mkdir(parents=True, exist_ok=True)
        self._backup(target)
        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")
        os.replace(tmp, target)
        self.cfg = load_config(target)
        return self.cfg

    def save_data(self, data: dict[str, Any]) -> OzekConfig:
        """Structured save. Re-dumps YAML; keeps the file's leading comment block."""
        header = ""
        src = self.cfg.path
        if src is not None and src.is_file():
            header = leading_comments(src.read_text(encoding="utf-8"))
        if is_example(src):
            header = "# Personal Ozek config (written by the web UI)."
        return self.save_text(dump_yaml(data, header))

    def _data(self) -> dict[str, Any]:
        import copy

        # The bundled example's demo presets must not leak into a new personal config.
        if is_example(self.cfg.path):
            return {}
        return copy.deepcopy(self.cfg.raw)

    def upsert_preset(self, name: str, body: dict[str, Any], *, old_name: Optional[str] = None) -> OzekConfig:
        name = name.strip()
        if not name:
            raise ValueError("preset name required")
        clean = {k: v for k, v in body.items() if v is not None and v != ""}
        errors, _ = validate_preset(name, clean)
        if errors:
            raise ValueError("; ".join(errors))
        data = self._data()
        presets = dict(data.get("presets") or {})
        if old_name and old_name != name:
            if name in presets:
                raise ValueError(f"preset {name!r} already exists")
            # keep position on rename
            presets = {(name if k == old_name else k): (clean if k == old_name else v) for k, v in presets.items()}
        else:
            presets[name] = clean
        data["presets"] = presets
        return self.save_data(data)

    def delete_preset(self, name: str) -> OzekConfig:
        data = self._data()
        presets = dict(data.get("presets") or {})
        if name not in presets:
            raise KeyError(f"unknown preset {name!r}")
        del presets[name]
        data["presets"] = presets
        return self.save_data(data)

    def update_settings(self, patch: dict[str, Any]) -> OzekConfig:
        data = self._data()
        for key in ("default_profile", "default_model", "max_context_tokens", "models_dir"):
            if key in patch:
                v = patch[key]
                if v is None or v == "":
                    data.pop(key, None)
                else:
                    data[key] = int(v) if key == "max_context_tokens" else v
        if "server" in patch and isinstance(patch["server"], dict):
            server = dict(data.get("server") or {})
            server.update({k: v for k, v in patch["server"].items() if v not in (None, "")})
            data["server"] = server
        # keep presets last for readability
        if "presets" in data:
            data["presets"] = data.pop("presets")
        return self.save_data(data)

    def backups(self) -> list[dict[str, Any]]:
        target = self.path
        bdir = target.parent / BACKUP_DIR
        if not bdir.is_dir():
            return []
        out = []
        for p in sorted(bdir.glob(f"{target.stem}.*{target.suffix}"), reverse=True):
            st = p.stat()
            out.append({"name": p.name, "size": st.st_size, "mtime": st.st_mtime})
        return out

    def read_backup(self, name: str) -> str:
        bdir = (self.path.parent / BACKUP_DIR).resolve()
        p = (bdir / name).resolve()
        if p.parent != bdir or not p.is_file():
            raise FileNotFoundError(name)
        return p.read_text(encoding="utf-8")
