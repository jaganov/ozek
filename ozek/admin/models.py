"""Local model registry: scan folders + HF cache, detect format, delete.

Format detection (per model folder):
  * ``mlx``     — safetensors header ``__metadata__.format == "mlx"`` or MLX
                  ``quantization`` block in ``config.json``. Loads in Ozek.
  * ``hf``      — Hugging Face safetensors / PyTorch weights. Convert to MLX
                  (``mlx_lm convert``) when the architecture is supported.
  * ``gguf``    — llama.cpp weights. Not loadable / convertible by mlx-lm.
  * ``unknown`` — no recognizable weights (incomplete download, adapters, …).
"""

from __future__ import annotations

import ast
import importlib.util
import json
import os
import re
import shutil
import struct
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Optional

WEIGHT_SUFFIXES = (".safetensors", ".bin", ".pt", ".pth", ".gguf", ".npz")


@lru_cache(maxsize=1)
def mlx_supported_types() -> frozenset[str]:
    """``model_type`` values mlx-lm can build (without importing MLX / Metal)."""
    try:
        spec = importlib.util.find_spec("mlx_lm")
    except (ImportError, ValueError):
        spec = None
    if spec is None or not spec.submodule_search_locations:
        return frozenset()
    root = Path(list(spec.submodule_search_locations)[0])
    names = {
        p.stem
        for p in (root / "models").glob("*.py")
        if not p.stem.startswith("_")
    }
    try:
        src = (root / "utils.py").read_text(encoding="utf-8")
        m = re.search(r"MODEL_REMAPPING\s*=\s*(\{.*?\n\})", src, re.S)
        if m:
            remap = ast.literal_eval(m.group(1))
            names |= {k for k, v in remap.items() if v in names}
    except Exception:  # noqa: BLE001
        pass
    return frozenset(names)


def arch_supported(model_type: Optional[str]) -> Optional[bool]:
    if not model_type:
        return None
    types = mlx_supported_types()
    if not types:
        return None
    return model_type in types or model_type.replace("-", "_") in types


def _read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def safetensors_metadata(path: Path) -> dict[str, Any]:
    try:
        with open(path, "rb") as f:
            n = struct.unpack("<Q", f.read(8))[0]
            if n <= 0 or n > 100_000_000:
                return {}
            header = json.loads(f.read(n))
        meta = header.get("__metadata__") or {}
        return meta if isinstance(meta, dict) else {}
    except (OSError, ValueError, struct.error):
        return {}


def dir_size(path: Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.stat(os.path.join(root, name)).st_size
            except OSError:
                pass
    return total


def _chat_template(path: Path) -> str:
    jinja = path / "chat_template.jinja"
    if jinja.is_file():
        try:
            return jinja.read_text(encoding="utf-8")
        except OSError:
            return ""
    tc = _read_json(path / "tokenizer_config.json")
    tpl = tc.get("chat_template")
    if isinstance(tpl, list):
        return " ".join(str(t.get("template", "")) for t in tpl if isinstance(t, dict))
    return str(tpl or "")


def quant_info(cfg: dict[str, Any]) -> Optional[dict[str, Any]]:
    q = cfg.get("quantization")
    if isinstance(q, dict) and "bits" in q:
        mixed = any(isinstance(v, dict) for v in q.values())
        return {
            "kind": "mlx",
            "bits": q.get("bits"),
            "group_size": q.get("group_size"),
            "mode": q.get("mode", "affine"),
            "mixed": mixed,
        }
    qc = cfg.get("quantization_config")
    if isinstance(qc, dict):
        if "quant_method" not in qc and "bits" in qc:
            return {
                "kind": "mlx",
                "bits": qc.get("bits"),
                "group_size": qc.get("group_size"),
                "mode": qc.get("mode", "affine"),
                "mixed": any(isinstance(v, dict) for v in qc.values()),
            }
        return {
            "kind": str(qc.get("quant_method") or "hf"),
            "bits": qc.get("bits") or (4 if qc.get("load_in_4bit") else None),
            "group_size": qc.get("group_size"),
            "mode": None,
            "mixed": False,
        }
    return None


def describe_template(template: str, name: str = "") -> dict[str, bool]:
    t = template or ""
    lname = name.lower()
    return {
        "harmony": "<|channel|>" in t,
        "thinking": (
            "<|channel|>" in t
            or "enable_thinking" in t
            or "<think>" in t
            or "thinking" in lname
            or "reasoning" in lname
        ),
        "has_chat_template": bool(t.strip()),
    }


def context_length(cfg: dict[str, Any]) -> Optional[int]:
    for src in (cfg, cfg.get("text_config") or {}):
        for key in ("max_position_embeddings", "max_seq_len", "n_positions", "seq_length"):
            v = src.get(key) if isinstance(src, dict) else None
            if isinstance(v, int) and v > 0:
                return v
    return None


def kv_bytes_per_token(cfg: dict[str, Any]) -> Optional[int]:
    """fp16 K+V bytes per context token (rough; ignores sliding windows / MLA)."""
    src = cfg.get("text_config") if isinstance(cfg.get("text_config"), dict) else cfg
    try:
        layers = int(src["num_hidden_layers"])
        heads = int(src.get("num_attention_heads") or 0)
        kv_heads = int(src.get("num_key_value_heads") or heads)
        head_dim = int(src.get("head_dim") or (int(src["hidden_size"]) // heads))
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        return None
    if layers <= 0 or kv_heads <= 0 or head_dim <= 0:
        return None
    return 2 * layers * kv_heads * head_dim * 2


def inspect_dir(path: Path, *, name: Optional[str] = None) -> dict[str, Any]:
    """Describe one model folder. Never raises for unreadable folders."""
    path = Path(path)
    files: list[Path] = []
    try:
        files = [p for p in path.iterdir() if p.is_file() or p.is_symlink()]
    except OSError:
        pass
    fnames = [p.name for p in files]
    weights = [p for p in files if p.suffix in WEIGHT_SUFFIXES]
    gguf = [p for p in weights if p.suffix == ".gguf"]
    st = sorted(p for p in weights if p.suffix == ".safetensors")
    torch_bins = [p for p in weights if p.suffix in (".bin", ".pt", ".pth")]
    cfg = _read_json(path / "config.json")
    gen_cfg = _read_json(path / "generation_config.json")
    quant = quant_info(cfg)
    st_meta = safetensors_metadata(st[0]) if st else {}
    model_type = cfg.get("model_type") or (cfg.get("text_config") or {}).get("model_type")
    supported = arch_supported(model_type)
    index = _read_json(path / "model.safetensors.index.json")

    if gguf and not st:
        fmt = "gguf"
    elif st and (st_meta.get("format") == "mlx" or (quant and quant["kind"] == "mlx")):
        fmt = "mlx"
    elif st or torch_bins:
        fmt = "hf"
    else:
        fmt = "unknown"

    display = name or path.name
    tpl = describe_template(_chat_template(path), display)
    size = dir_size(path)
    # Unquantized HF safetensors of a supported arch also load via mlx-lm
    # (converted on the fly); convert anyway for quantization + faster loads.
    loadable = fmt == "mlx" or (fmt == "hf" and bool(st) and supported is True)
    convertible = fmt == "hf" and supported is not False and bool(cfg)
    if fmt == "mlx" and quant is None:
        convertible = supported is not False  # bf16 MLX → quantize
    return {
        "name": display,
        "path": str(path),
        "format": fmt,
        "loadable": loadable,
        "convertible": convertible,
        "model_type": model_type,
        "architectures": cfg.get("architectures"),
        "arch_supported": supported,
        "quant": quant,
        "dtype": cfg.get("torch_dtype") or cfg.get("dtype"),
        "params": (index.get("metadata") or {}).get("total_parameters"),
        "context_length": context_length(cfg),
        "kv_bytes_per_token": kv_bytes_per_token(cfg),
        "size_bytes": size,
        "files": len(fnames),
        "weight_files": [p.name for p in weights][:50],
        "has_config": bool(cfg),
        "has_tokenizer": any(n.startswith("tokenizer") for n in fnames),
        "custom_code": any(n.endswith(".py") for n in fnames) or "auto_map" in cfg,
        "generation_config": gen_cfg,
        **tpl,
    }


def _looks_like_model(path: Path) -> bool:
    try:
        return (path / "config.json").is_file() or any(
            p.suffix in WEIGHT_SUFFIXES for p in path.iterdir()
        )
    except OSError:
        return False


def scan_local(models_dir: Path, extra_paths: Iterable[str] = ()) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    candidates: list[Path] = []
    if models_dir.is_dir():
        for p in sorted(models_dir.iterdir()):
            if p.is_dir() and not p.name.startswith("."):
                if _looks_like_model(p):
                    candidates.append(p)
                else:
                    # one level of org/name nesting
                    candidates.extend(
                        c for c in sorted(p.iterdir()) if c.is_dir() and _looks_like_model(c)
                    )
    for raw in extra_paths:
        p = Path(raw).expanduser()
        if p.is_dir():
            candidates.append(p)
    for p in candidates:
        key = str(p.resolve())
        if key in seen:
            continue
        seen.add(key)
        info = inspect_dir(p)
        info["source"] = "local"
        info["id"] = str(p)
        info["deletable"] = _is_within(p, models_dir)
        out.append(info)
    return out


def scan_hf_cache() -> list[dict[str, Any]]:
    try:
        from huggingface_hub import scan_cache_dir
    except ImportError:
        return []
    try:
        cache = scan_cache_dir()
    except Exception:  # noqa: BLE001
        return []
    out: list[dict[str, Any]] = []
    for repo in cache.repos:
        if repo.repo_type != "model" or not repo.revisions:
            continue
        rev = max(repo.revisions, key=lambda r: r.last_modified)
        info = inspect_dir(Path(rev.snapshot_path), name=repo.repo_id)
        info.update(
            {
                "source": "hf_cache",
                "id": repo.repo_id,
                "repo_id": repo.repo_id,
                "size_bytes": repo.size_on_disk,
                "revision": rev.commit_hash,
                "deletable": True,
            }
        )
        out.append(info)
    return out


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return path.resolve() != root.resolve()
    except (ValueError, OSError):
        return False


def delete_local(path: Path, models_dir: Path) -> None:
    if not _is_within(path, models_dir):
        raise PermissionError(f"refusing to delete outside models_dir: {path}")
    if not path.is_dir():
        raise FileNotFoundError(str(path))
    shutil.rmtree(path)


def delete_hf_cache(repo_id: str) -> int:
    from huggingface_hub import scan_cache_dir

    cache = scan_cache_dir()
    for repo in cache.repos:
        if repo.repo_type == "model" and repo.repo_id == repo_id:
            hashes = [r.commit_hash for r in repo.revisions]
            strategy = cache.delete_revisions(*hashes)
            freed = strategy.expected_freed_size
            strategy.execute()
            # Remove the now-empty repo folder too.
            shutil.rmtree(repo.repo_path, ignore_errors=True)
            return freed
    raise FileNotFoundError(f"not in HF cache: {repo_id}")
