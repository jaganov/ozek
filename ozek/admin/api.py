"""``/api/*`` routes for the Ozek web UI.

Kept separate from the public ``/v1/*`` agent contract: these endpoints mutate
local files (download, convert, delete, edit config) and are same-origin only.
"""

from __future__ import annotations

import re
import shutil
import time
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import parse_qs

from ..config import OzekConfig, load_config, resolve_model_from_config
from ..profiles import DEFAULT_PROFILE_ID, PROFILE_ALIASES, list_profiles, resolve_model
from ..runtime import BusyError, runtime
from . import defaults, hub, models
from .config_store import ConfigStore, is_example, models_dir_for, writable_path
from .jobs import Job, convert_cmd, jobs, worker_cmd
from .logbuf import log, logs
from .system import system_info, total_memory_bytes


class ApiError(Exception):
    def __init__(self, status: int, message: str, **extra: Any) -> None:
        super().__init__(message)
        self.status = status
        self.extra = extra


Route = Callable[[dict[str, Any], dict[str, list[str]], re.Match], Any]


def _q(query: dict[str, list[str]], key: str, default: Optional[str] = None) -> Optional[str]:
    v = query.get(key)
    return v[0] if v else default


def _safe_name(name: str) -> str:
    n = re.sub(r"[^\w.\-]+", "-", (name or "").strip()).strip("-.")
    if not n:
        raise ApiError(400, "destination folder name required")
    return n


class AdminAPI:
    def __init__(self, get_config: Callable[[], OzekConfig], set_config: Callable[[OzekConfig], None]) -> None:
        self._get_config = get_config
        self._set_config = set_config
        self.loading: Optional[str] = None
        self._routes: list[tuple[str, re.Pattern, Route]] = []
        r = self._route
        r("GET", r"/api/status", self.status)
        r("GET", r"/api/system", lambda b, q, m: system_info(self.models_dir))
        r("GET", r"/api/history", lambda b, q, m: {"history": runtime.history()})
        r("GET", r"/api/models", self.list_models)
        r("POST", r"/api/models/inspect", self.inspect_model)
        r("POST", r"/api/models/delete", self.delete_model)
        r("POST", r"/api/models/suggest", self.suggest_local)
        r("GET", r"/api/hub/search", self.hub_search)
        r("GET", r"/api/hub/model", self.hub_model)
        r("POST", r"/api/download", self.start_download)
        r("POST", r"/api/convert", self.start_convert)
        r("GET", r"/api/jobs", lambda b, q, m: {"jobs": jobs.list()})
        r("POST", r"/api/jobs/clear", lambda b, q, m: {"removed": jobs.clear_finished()})
        r("GET", r"/api/jobs/(?P<id>\w+)", self.job_detail)
        r("POST", r"/api/jobs/(?P<id>\w+)/cancel", lambda b, q, m: jobs.cancel(m["id"]).as_dict())
        r("POST", r"/api/runtime/load", self.runtime_load)
        r("POST", r"/api/runtime/unload", self.runtime_unload)
        r("GET", r"/api/config", lambda b, q, m: self.store.read())
        r("PUT", r"/api/config", self.config_save_text)
        r("POST", r"/api/config/validate", self.config_validate)
        r("POST", r"/api/config/reload", self.config_reload)
        r("PUT", r"/api/config/preset", self.preset_upsert)
        r("DELETE", r"/api/config/preset", self.preset_delete)
        r("PUT", r"/api/config/settings", self.settings_update)
        r("GET", r"/api/config/backups", lambda b, q, m: {"backups": self.store.backups()})
        r("GET", r"/api/config/backups/(?P<name>[\w.\-]+)", lambda b, q, m: {"text": self.store.read_backup(m["name"])})
        r("GET", r"/api/profiles", lambda b, q, m: {"profiles": list_profiles(), "aliases": PROFILE_ALIASES, "default": DEFAULT_PROFILE_ID})
        r("GET", r"/api/logs", self.get_logs)
        r("POST", r"/api/logs/clear", lambda b, q, m: (logs.clear(), {"ok": True})[1])
        r("GET", r"/api/docs/readme", self.readme)

    # ----- plumbing -------------------------------------------------------
    def _route(self, method: str, pattern: str, fn: Route) -> None:
        self._routes.append((method, re.compile(f"^{pattern}$"), fn))

    def dispatch(self, method: str, path: str, query: str, body: dict[str, Any]) -> Any:
        q = parse_qs(query or "")
        path_known = False
        for m, pat, fn in self._routes:
            match = pat.match(path)
            if not match:
                continue
            path_known = True
            if m == method:
                return fn(body, q, match)
        if path_known:
            raise ApiError(405, "method not allowed")
        raise ApiError(404, "not found")

    @property
    def cfg(self) -> OzekConfig:
        return self._get_config()

    @property
    def store(self) -> ConfigStore:
        return ConfigStore(self.cfg)

    @property
    def models_dir(self) -> Path:
        return models_dir_for(self.cfg)

    def _commit(self, cfg: OzekConfig) -> dict[str, Any]:
        self._set_config(cfg)
        log(f"config saved: {cfg.path}", source="config")
        return ConfigStore(cfg).read()

    # ----- status ---------------------------------------------------------
    def status(self, body, q, m) -> dict[str, Any]:
        info = runtime.info()
        info.pop("contract", None)
        active = jobs.active()
        return {
            "runtime": info,
            "loading": self.loading,
            "config": {
                "path": str(self.cfg.path) if self.cfg.path else None,
                "is_example": is_example(self.cfg.path),
                "write_path": str(writable_path(self.cfg)),
                "default_profile": self.cfg.default_profile,
                "default_model": self.cfg.default_model,
                "presets": len(self.cfg.presets),
                "models_dir": str(self.models_dir),
            },
            "jobs_active": [j.as_dict() for j in active],
            "system": system_info(self.models_dir),
            "server_time": time.time(),
        }

    # ----- local models ---------------------------------------------------
    @staticmethod
    def _norm(ref: Optional[str]) -> Optional[str]:
        """Model reference key: resolved folder for paths, repo id otherwise."""
        if not ref:
            return None
        s = str(ref)
        if s.startswith(("/", "~", ".")):
            try:
                return str(Path(s).expanduser().resolve())
            except OSError:
                return s
        return s

    def _preset_models(self) -> dict[str, list[str]]:
        used: dict[str, list[str]] = {}
        for name, body in self.cfg.presets.items():
            ref = body.get("model")
            if not ref and body.get("profile"):
                try:
                    ref = resolve_model(profile=str(body["profile"]))
                except KeyError:
                    ref = None
            key = self._norm(ref)
            if key:
                used.setdefault(key, []).append(name)
        dm = self._norm(self.cfg.default_model)
        if dm:
            used.setdefault(dm, []).append("(default_model)")
        return used

    def _item_key(self, item: dict[str, Any]) -> Optional[str]:
        return item["id"] if item["source"] == "hf_cache" else self._norm(item["path"])

    def list_models(self, body, q, m) -> dict[str, Any]:
        used = self._preset_models()
        extra = [k for k in used if k.startswith("/")]
        local = models.scan_local(self.models_dir, extra)
        cache = models.scan_hf_cache() if _q(q, "hf_cache", "1") != "0" else []
        loaded = self._norm(runtime.model_id)
        total = total_memory_bytes()
        for item in local + cache:
            key = self._item_key(item)
            item["used_by"] = used.get(key or "", [])
            item["loaded"] = bool(loaded) and loaded == key
            item["fit"] = defaults.memory_fit(item.get("size_bytes"), total)
            item.pop("generation_config", None)
        return {
            "models_dir": str(self.models_dir),
            "models_dir_exists": self.models_dir.is_dir(),
            "local": local,
            "hf_cache": cache,
            "loaded": loaded,
        }

    def _resolve_local(self, source: str, ident: str) -> tuple[Path, str]:
        """→ (folder, model ref for presets)."""
        if source == "hf_cache":
            for item in models.scan_hf_cache():
                if item["id"] == ident:
                    return Path(item["path"]), ident
            raise ApiError(404, f"not in HF cache: {ident}")
        p = Path(ident).expanduser()
        if not p.is_dir():
            raise ApiError(404, f"folder not found: {ident}")
        return p, str(p)

    def inspect_model(self, body, q, m) -> dict[str, Any]:
        path, ref = self._resolve_local(str(body.get("source") or "local"), str(body.get("id") or ""))
        info = models.inspect_dir(path, name=ref if body.get("source") == "hf_cache" else None)
        return info

    def suggest_local(self, body, q, m) -> dict[str, Any]:
        source = str(body.get("source") or "local")
        path, ref = self._resolve_local(source, str(body.get("id") or ""))
        info = models.inspect_dir(path, name=ref if source == "hf_cache" else None)
        if source == "hf_cache":
            info["size_bytes"] = models.dir_size(path)
        total = total_memory_bytes()
        return {
            "model": info,
            "preset": defaults.suggest_preset(info, model_ref=ref, total_memory=total),
            "conversion": defaults.suggest_conversion(info, total),
            "convert_source": str(path),
        }

    def delete_model(self, body, q, m) -> dict[str, Any]:
        source = str(body.get("source") or "local")
        ident = str(body.get("id") or "")
        key = ident if source == "hf_cache" else self._norm(ident)
        if runtime.model_id and self._norm(runtime.model_id) == key:
            raise ApiError(409, "model is loaded — unload it first")
        used = [n for n in self._preset_models().get(key or "", []) if not n.startswith("(")]
        try:
            if source == "hf_cache":
                freed = models.delete_hf_cache(ident)
            else:
                p = Path(ident).expanduser()
                freed = models.dir_size(p) if p.is_dir() else 0
                models.delete_local(p, self.models_dir)
        except PermissionError as e:
            raise ApiError(403, str(e)) from e
        except FileNotFoundError as e:
            raise ApiError(404, str(e)) from e
        log(f"deleted model {source}:{ident} ({freed / 1e9:.2f} GB)", source="models")
        result: dict[str, Any] = {"ok": True, "freed_bytes": freed}
        if body.get("remove_presets") and used:
            data = dict(self.cfg.raw)
            presets = {k: v for k, v in (data.get("presets") or {}).items() if k not in used}
            if len(presets) != len(data.get("presets") or {}):
                data["presets"] = presets
                self._set_config(self.store.save_data(data))
                result["removed_presets"] = used
        return result

    # ----- hub ------------------------------------------------------------
    def hub_search(self, body, q, m) -> dict[str, Any]:
        try:
            results = hub.search(
                _q(q, "q", "") or "",
                mlx_only=_q(q, "mlx", "1") != "0",
                author=_q(q, "author"),
                sort=_q(q, "sort", "downloads") or "downloads",
                limit=int(_q(q, "limit", "30") or 30),
                pipeline_tag=_q(q, "pipeline", "text-generation") or None,
            )
        except Exception as e:  # noqa: BLE001
            raise ApiError(502, f"Hugging Face search failed: {e}") from e
        return {"results": results}

    def hub_model(self, body, q, m) -> dict[str, Any]:
        ref = _q(q, "id") or ""
        try:
            hub.parse_repo_ref(ref)
        except ValueError as e:
            raise ApiError(400, str(e)) from e
        try:
            info = hub.describe_repo(ref)
        except Exception as e:  # noqa: BLE001
            msg = str(e)
            status = 404 if "404" in msg or "not found" in msg.lower() else 502
            if "401" in msg or "403" in msg or "gated" in msg.lower():
                status = 403
                msg = f"{msg} — gated/private repo: run `huggingface-cli login` or set HF_TOKEN"
            raise ApiError(status, msg) from e
        total = total_memory_bytes()
        name = info["repo_id"].split("/")[-1]
        dest = self.models_dir / name
        local_copy = None
        for item in models.scan_local(self.models_dir):
            if Path(item["path"]).name == name:
                local_copy = item["path"]
        in_cache = any(i["id"] == info["repo_id"] for i in models.scan_hf_cache())
        conversion = defaults.suggest_conversion(info, total) if info["format"] == "hf" else None
        sized = info
        if conversion and conversion["estimates"]:
            # Size the preset for the quantized output, not the bf16 source.
            est = conversion["estimates"].get(f"{conversion['q_bits']}bit")
            sized = {**info, "size_bytes": est or info["size_bytes"]}
            dest = self.models_dir / conversion["dest_name"]
        suggestion = defaults.suggest_preset(sized, model_ref=str(dest), total_memory=total)
        return {
            "model": info,
            "preset": suggestion,
            "conversion": conversion,
            "dest_name": name,
            "local_copy": local_copy,
            "in_hf_cache": in_cache,
            "models_dir": str(self.models_dir),
        }

    # ----- jobs -----------------------------------------------------------
    def job_detail(self, body, q, m) -> dict[str, Any]:
        after = int(_q(q, "log_after", "0") or 0)
        return jobs.get(m["id"]).as_dict(log_after=after)

    def _maybe_add_preset(self, job: Job, model_ref: str) -> None:
        spec = job.params.get("preset")
        if not spec or not spec.get("name"):
            return
        body = dict(spec.get("body") or {})
        body["model"] = model_ref
        self._set_config(self.store.upsert_preset(str(spec["name"]), body))
        job.add_log(f"preset {spec['name']!r} saved → {self.store.path}")
        job.result["preset"] = spec["name"]
        if not (self.cfg.default_model or self.cfg.default_profile):
            # first model: make it what the server loads at start
            self._set_config(self.store.update_settings({"default_model": model_ref}))
            job.add_log(f"default_model → {model_ref}")

    def start_download(self, body, q, m) -> dict[str, Any]:
        ref = str(body.get("repo_id") or "")
        try:
            repo_id, rev = hub.parse_repo_ref(ref)
        except ValueError as e:
            raise ApiError(400, str(e)) from e
        revision = body.get("revision") or rev
        dest_name = _safe_name(str(body.get("dest_name") or repo_id.split("/")[-1]))
        dest = self.models_dir / dest_name
        if dest.exists() and any(dest.iterdir()) and not body.get("resume", True):
            raise ApiError(409, f"destination exists: {dest}")
        for j in jobs.active():
            if j.kind == "download" and j.params.get("dest") == str(dest):
                raise ApiError(409, "already downloading to this folder", job=j.id)
        plan = body.get("plan") or {}
        ignore = plan.get("ignore_patterns") or hub.ALWAYS_IGNORE
        total = int(plan.get("total_bytes") or 0)
        convert = body.get("convert")
        job = Job(
            kind="download",
            title=f"{repo_id} → {dest}",
            params={
                "repo_id": repo_id,
                "revision": revision,
                "dest": str(dest),
                "preset": None if convert else body.get("preset"),
                "convert": convert,
            },
        )
        job.bytes_total = total
        job.stage = "downloading"

        def target(j: Job) -> None:
            self.models_dir.mkdir(parents=True, exist_ok=True)
            args = {
                "repo_id": repo_id,
                "revision": revision,
                "local_dir": str(dest),
                "ignore_patterns": ignore,
            }
            jobs.run_process(j, worker_cmd("download", args), watch_dir=dest)
            # drop huggingface_hub's local-dir bookkeeping
            shutil.rmtree(dest / ".cache", ignore_errors=True)
            j.bytes_done = models.dir_size(dest)
            j.result["path"] = str(dest)
            j.stage = "done"

        def on_done(j: Job) -> None:
            if convert:
                self._submit_convert(
                    {**convert, "source": str(dest), "preset": body.get("preset"), "delete_source": convert.get("delete_source")},
                    parent=j.id,
                )
            else:
                self._maybe_add_preset(j, str(dest))

        jobs.submit(job, target, on_done=on_done)
        return job.as_dict()

    def start_convert(self, body, q, m) -> dict[str, Any]:
        source = str(body.get("source") or "")
        if not source:
            raise ApiError(400, "source required (local folder or HF repo id)")
        return self._submit_convert(body).as_dict()

    def _submit_convert(self, params: dict[str, Any], *, parent: Optional[str] = None) -> Job:
        source = str(params["source"])
        dest_name = _safe_name(str(params.get("dest_name") or Path(source).name + "-mlx"))
        dest = self.models_dir / dest_name
        if dest.exists():
            raise ApiError(409, f"destination already exists: {dest}")
        src_path = Path(source).expanduser()
        src_size = models.dir_size(src_path) if src_path.is_dir() else 0
        bits = params.get("q_bits") or 4
        quantize = params.get("quantize", True)
        bpw = {"mixed_2_6": 3.2, "mixed_3_4": 3.6, "mixed_3_6": 4.13, "mixed_4_6": 5.0}.get(
            str(params.get("recipe") or ""), float(bits) + 0.5
        )
        info = models.inspect_dir(src_path) if src_path.is_dir() else {}
        src_bits = (info.get("quant") or {}).get("bits") or 16
        expected = int(src_size * (bpw if quantize else 16) / src_bits) if src_size else 0
        cmd_params = {**params, "dest": str(dest), "q_group_size": params.get("q_group_size") or 64}
        job = Job(
            kind="convert",
            title=f"{Path(source).name} → {dest_name}",
            params={**cmd_params, "source": source},
            parent=parent,
        )
        job.bytes_total = expected
        job.stage = "loading"

        phases = {"[INFO] Loading": ("loading", 0.02), "[INFO] Using dtype": ("casting", 0.05), "[INFO] Quantizing": ("quantizing", 0.08), "[INFO] Dequantizing": ("dequantizing", 0.08)}

        def on_line(j: Job, line: str) -> None:
            for key, (stage, floor) in phases.items():
                if line.startswith(key):
                    j.stage = stage
                    j.progress = max(j.progress or 0, floor)

        def on_tick(j: Job) -> None:
            if j.bytes_done > 0 and j.stage in ("loading", "casting", "quantizing", "dequantizing"):
                j.stage = "saving"

        def target(j: Job) -> None:
            if runtime.busy:
                j.add_log("note: a generation is running; conversion competes for GPU memory")
            self.models_dir.mkdir(parents=True, exist_ok=True)
            try:
                jobs.run_process(j, convert_cmd(cmd_params), watch_dir=dest, on_line=on_line, on_tick=on_tick)
            except Exception:
                if dest.exists() and j._cancel.is_set():
                    shutil.rmtree(dest, ignore_errors=True)
                    j.add_log(f"removed partial output {dest}")
                raise
            j.result["path"] = str(dest)
            j.result["size_bytes"] = models.dir_size(dest)
            j.stage = "done"

        def on_done(j: Job) -> None:
            self._maybe_add_preset(j, str(dest))
            if params.get("delete_source") and src_path.is_dir():
                try:
                    models.delete_local(src_path, self.models_dir)
                    j.add_log(f"deleted source {src_path}")
                except Exception as e:  # noqa: BLE001
                    j.add_log(f"keep source: {e}")

        jobs.submit(job, target, on_done=on_done)
        return job

    # ----- runtime --------------------------------------------------------
    def runtime_load(self, body, q, m) -> dict[str, Any]:
        if self.loading:
            raise ApiError(409, f"already loading {self.loading}")
        preset = body.get("preset")
        base: dict[str, Any] = {}
        if preset:
            try:
                base = self.cfg.get_preset(str(preset))
            except KeyError as e:
                raise ApiError(400, str(e)) from e
        model, profile = resolve_model_from_config(
            self.cfg,
            model=body.get("model") or base.get("model"),
            profile=body.get("profile") or base.get("profile"),
        )
        try:
            model_id = resolve_model(model=model, profile=profile or DEFAULT_PROFILE_ID)
        except KeyError as e:
            raise ApiError(400, str(e)) from e
        job = Job(kind="load", title=f"load {model_id}", params={"model": model_id})
        job.stage = "loading weights"

        def target(j: Job) -> None:
            self.loading = model_id
            try:
                secs = runtime.load(model_id, force=bool(body.get("force")))
                j.result = {"model": model_id, "load_s": round(secs, 2)}
                j.add_log(f"loaded in {secs:.2f}s")
                log(f"loaded {model_id} in {secs:.2f}s", source="runtime")
            finally:
                self.loading = None

        jobs.submit(job, target)
        return job.as_dict()

    def runtime_unload(self, body, q, m) -> dict[str, Any]:
        prev = runtime.model_id
        try:
            runtime.unload()
        except BusyError as e:
            raise ApiError(503, str(e), code="busy") from e
        log(f"unloaded {prev}", source="runtime")
        return {"ok": True, "unloaded": prev}

    # ----- config ---------------------------------------------------------
    def config_validate(self, body, q, m) -> dict[str, Any]:
        from .config_store import parse_text, validate

        try:
            data = parse_text(str(body.get("text") or ""))
        except ValueError as e:
            return {"errors": [str(e)], "warnings": []}
        return validate(data)

    def config_save_text(self, body, q, m) -> dict[str, Any]:
        try:
            cfg = self.store.save_text(str(body.get("text") or ""))
        except ValueError as e:
            raise ApiError(400, str(e)) from e
        return self._commit(cfg)

    def config_reload(self, body, q, m) -> dict[str, Any]:
        path = self.cfg.path
        cfg = load_config(path) if path else load_config()
        self._set_config(cfg)
        return ConfigStore(cfg).read()

    def preset_upsert(self, body, q, m) -> dict[str, Any]:
        try:
            cfg = self.store.upsert_preset(
                str(body.get("name") or ""),
                dict(body.get("body") or {}),
                old_name=body.get("old_name"),
            )
        except ValueError as e:
            raise ApiError(400, str(e)) from e
        return self._commit(cfg)

    def preset_delete(self, body, q, m) -> dict[str, Any]:
        name = _q(q, "name") or str(body.get("name") or "")
        try:
            cfg = self.store.delete_preset(name)
        except KeyError as e:
            raise ApiError(404, str(e)) from e
        return self._commit(cfg)

    def settings_update(self, body, q, m) -> dict[str, Any]:
        try:
            cfg = self.store.update_settings(body)
        except ValueError as e:
            raise ApiError(400, str(e)) from e
        return self._commit(cfg)

    # ----- logs / docs ----------------------------------------------------
    def get_logs(self, body, q, m) -> dict[str, Any]:
        after = int(_q(q, "after", "0") or 0)
        return {"lines": logs.since(after, source=_q(q, "source"))}

    def readme(self, body, q, m) -> dict[str, Any]:
        from ..config import package_root

        p = package_root() / "README.md"
        if p.is_file():
            text = p.read_text(encoding="utf-8")
        else:
            # installed package: README ships as the long description
            try:
                from importlib.metadata import metadata

                text = str(metadata("ozek").get_payload() or "")
            except Exception:  # noqa: BLE001
                text = ""
        return {"markdown": text.replace("assets/ozek-icon-256.png", "/ui/icon-96.png")}
