#!/usr/bin/env python3
"""Ozek local HTTP API for agents (stdlib only).

Endpoints:
  GET  /health
  GET  /v1/info
  GET  /v1/profiles
  GET  /v1/presets
  GET  /v1/contract
  POST /v1/generate
  POST /v1/chat/completions   (OpenAI-compatible subset; optional stream)
  POST /v1/cancel

Web UI (same process):
  GET  /ui/...                 Vue app (``ozek/webui_dist``)
  *    /api/...                admin API — same-origin only (see ``ozek.admin``)
"""

from __future__ import annotations

import argparse
import errno
import hmac
import json
import mimetypes
import os
import signal
import sys
import threading
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlparse

from ._version import __version__
from .admin.api import AdminAPI, ApiError
from .admin.config_store import is_example
from .admin.jobs import jobs
from .admin.logbuf import log
from .config import (
    OzekConfig,
    load_config,
    merge_preset_with_overrides,
    preset_to_generate_kwargs,
    resolve_model_from_config,
)
from .budget import ContextBudgetError
from .contract import contract_meta, normalize_generate_kwargs, openai_finish_reason
from .profiles import DEFAULT_PROFILE_ID, list_profiles, resolve_model
from .runtime import BusyError, runtime

# Set in main() from --config / discovery.
_CONFIG: OzekConfig = OzekConfig(path=None, raw={})

UI_DIST = Path(__file__).resolve().parent / "webui_dist"
_UI_ENABLED = True
_ADMIN_TOKEN: Optional[str] = None
_BIND_LOOPBACK = True
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def _get_config() -> OzekConfig:
    return _CONFIG


def _set_config(cfg: OzekConfig) -> None:
    global _CONFIG
    _CONFIG = cfg


_ADMIN = AdminAPI(_get_config, _set_config)

_UI_MISSING = b"""<!doctype html><meta charset="utf-8"><title>Ozek UI</title>
<body style="font-family:system-ui;padding:2rem;max-width:40rem">
<h1>Ozek web UI is not built</h1>
<p>Build it once (Node 18+):</p>
<pre>cd webui &amp;&amp; npm install &amp;&amp; npm run build</pre>
<p>The agent API on <code>/v1/*</code> works without it.</p></body>"""


def _read_json(handler: BaseHTTPRequestHandler) -> dict[str, Any]:
    length = int(handler.headers.get("Content-Length", "0"))
    raw = handler.rfile.read(length) if length else b"{}"
    if not raw:
        return {}
    return json.loads(raw.decode("utf-8"))


def _cors_headers(handler: BaseHTTPRequestHandler) -> None:
    """Allow local CaraAvatar (Vite / Tauri WebView) to call ozek-server."""
    origin = handler.headers.get("Origin") or "*"
    handler.send_header("Access-Control-Allow-Origin", origin)
    handler.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
    handler.send_header(
        "Access-Control-Allow-Headers", "Content-Type, Authorization"
    )
    handler.send_header("Access-Control-Allow-Credentials", "true")
    handler.send_header("Vary", "Origin")


def _send_json(handler: BaseHTTPRequestHandler, code: int, obj: Any) -> None:
    body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    handler.send_response(code)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    _cors_headers(handler)
    handler.end_headers()
    handler.wfile.write(body)


def _merge_request(req: dict[str, Any]) -> dict[str, Any]:
    """Apply optional YAML preset, then JSON body overrides → generate kwargs + model."""
    preset_name = req.get("preset")
    base: dict[str, Any] = {}
    if preset_name:
        base = _CONFIG.get_preset(str(preset_name))

    # Body fields that override preset (exclude meta keys).
    skip = {"preset", "messages", "stream", "prompt"}
    overrides = {k: v for k, v in req.items() if k not in skip and v is not None}
    merged = merge_preset_with_overrides(base, overrides=overrides)

    model, profile = resolve_model_from_config(
        _CONFIG,
        model=merged.get("model") or req.get("model") or runtime.model_id,
        profile=merged.get("profile") or req.get("profile"),
        preset=merged,
    )
    # normalize_generate_kwargs expects OpenAI-ish body; also accept preset-shaped.
    body_for_norm = dict(req)
    body_for_norm.update(merged)
    # Prefer preset-shaped conversion for sampler, then fill gaps via contract.
    kwargs = preset_to_generate_kwargs(merged)
    normalized = normalize_generate_kwargs(body_for_norm)
    for k, v in normalized.items():
        kwargs.setdefault(k, v)
    # Explicit merged values win
    kwargs.update(preset_to_generate_kwargs(merged))
    kwargs.setdefault("max_tokens", 128)
    kwargs.setdefault("temperature", 0.0)
    if _CONFIG.max_context_tokens is not None:
        kwargs.setdefault("max_context_tokens", _CONFIG.max_context_tokens)
    return {"model": model, "profile": profile, "kwargs": kwargs}


def _log_generate(kind: str, preset: Any, stats: Any) -> None:
    log(
        f"{kind} preset={preset or '-'} model={stats.model} "
        f"prompt={stats.prompt_tokens} tokens={stats.generation_tokens} "
        f"tps={stats.generation_tps} ttft={stats.ttft_s}s finish={stats.finish_reason}",
        source="generate",
        echo=False,
    )


class Handler(BaseHTTPRequestHandler):
    server_version = f"Ozek/{__version__}"

    def log_message(self, fmt: str, *args: Any) -> None:
        path = urlparse(self.path).path if hasattr(self, "path") else ""
        status = str(args[1]) if len(args) > 1 else ""
        quiet = (
            path.startswith(("/ui", "/api/"))
            or path in ("/", "/health", "/v1/health", "/v1/presets", "/favicon.ico")
        ) and status.startswith(("2", "3"))
        line = "%s - %s" % (self.address_string(), fmt % args)
        if quiet:
            return
        log(line, level="warn" if status.startswith(("4", "5")) else "info", source="http")

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        if not urlparse(self.path).path.startswith("/api/"):
            _cors_headers(self)
        self.send_header("Content-Length", "0")
        self.end_headers()

    # ----- admin API / static UI -------------------------------------------
    def _admin_denied(self) -> Optional[tuple[int, str]]:
        """Same-origin + host checks: /api mutates local files."""
        host_hdr = self.headers.get("Host") or ""
        origin = self.headers.get("Origin")
        if origin is not None:
            if origin == "null" or urlparse(origin).netloc != host_hdr:
                return 403, "cross-origin admin request rejected"
        if _ADMIN_TOKEN:
            auth = self.headers.get("Authorization") or ""
            tok = auth[7:] if auth.lower().startswith("bearer ") else self.headers.get("X-Ozek-Token") or ""
            if not hmac.compare_digest(tok.encode(), _ADMIN_TOKEN.encode()):
                return 401, "admin token required"
            return None
        if not _BIND_LOOPBACK:
            return 403, "admin API disabled on a non-loopback bind; start with --admin-token"
        hostname = (urlparse("//" + host_hdr).hostname or "").lower()
        if hostname not in _LOOPBACK_HOSTS:
            return 403, f"host {hostname!r} not allowed"
        return None

    def _admin(self, method: str) -> None:
        denied = self._admin_denied()
        if denied:
            _send_json(self, denied[0], {"error": denied[1], "code": "forbidden"})
            return
        parsed = urlparse(self.path)
        try:
            body = _read_json(self) if method in ("POST", "PUT", "DELETE") else {}
        except json.JSONDecodeError:
            _send_json(self, 400, {"error": "invalid json"})
            return
        try:
            result = _ADMIN.dispatch(method, parsed.path, parsed.query, body)
            self._send_admin(200, result)
        except ApiError as e:
            self._send_admin(e.status, {"error": str(e), **e.extra})
        except KeyError as e:
            self._send_admin(404, {"error": str(e).strip("'\"")})
        except (ValueError, FileNotFoundError, PermissionError) as e:
            self._send_admin(400, {"error": str(e)})
        except Exception as e:  # noqa: BLE001
            log(f"admin {method} {parsed.path} failed: {e!r}", level="error", source="server")
            self._send_admin(500, {"error": str(e)})

    def _send_admin(self, code: int, obj: Any) -> None:
        body = json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _serve_ui(self, path: str) -> None:
        index = UI_DIST / "index.html"
        if not index.is_file():
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(_UI_MISSING)))
            self.end_headers()
            self.wfile.write(_UI_MISSING)
            return
        rel = path[len("/ui"):].lstrip("/")
        target = (UI_DIST / rel).resolve() if rel else index
        root = UI_DIST.resolve()
        inside = target == root or root in target.parents
        if not inside or not target.is_file():
            target = index  # SPA fallback (client-side routes)
        data = target.read_bytes()
        ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        immutable = "/assets/" in target.as_posix()
        self.send_header(
            "Cache-Control", "public, max-age=31536000, immutable" if immutable else "no-cache"
        )
        self.end_headers()
        self.wfile.write(data)

    def _redirect(self, location: str) -> None:
        self.send_response(302)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_PUT(self) -> None:  # noqa: N802
        if urlparse(self.path).path.startswith("/api/") and _UI_ENABLED:
            self._admin("PUT")
            return
        _send_json(self, 404, {"error": "not found"})

    def do_DELETE(self) -> None:  # noqa: N802
        if urlparse(self.path).path.startswith("/api/") and _UI_ENABLED:
            self._admin("DELETE")
            return
        _send_json(self, 404, {"error": "not found"})

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if _UI_ENABLED:
            if path == "/":
                self._redirect("/ui/")
                return
            if path == "/favicon.ico":
                self._redirect("/ui/icon-32.png")
                return
            if path == "/ui" or path.startswith("/ui/"):
                self._serve_ui(path)
                return
            if path.startswith("/api/"):
                self._admin("GET")
                return
        if path in ("/health", "/v1/health"):
            _send_json(
                self,
                200,
                {"ok": True, "ready": runtime.ready, "busy": runtime.busy},
            )
            return
        if path in ("/v1/info", "/info"):
            info = runtime.info()
            info["config"] = _CONFIG.as_dict()
            _send_json(self, 200, info)
            return
        if path == "/v1/profiles":
            _send_json(self, 200, {"profiles": list_profiles()})
            return
        if path == "/v1/presets":
            _send_json(
                self,
                200,
                {
                    "config": str(_CONFIG.path) if _CONFIG.path else None,
                    "presets": _CONFIG.presets,
                },
            )
            return
        if path == "/v1/contract":
            _send_json(self, 200, contract_meta())
            return
        _send_json(self, 404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if _UI_ENABLED and path.startswith("/api/"):
            self._admin("POST")
            return
        try:
            req = _read_json(self)
        except json.JSONDecodeError:
            _send_json(self, 400, {"error": "invalid json"})
            return

        if path == "/v1/cancel":
            runtime.cancel()
            _send_json(self, 200, {"ok": True, "busy": runtime.busy})
            return
        if path == "/v1/generate":
            self._generate_simple(req)
            return
        if path == "/v1/chat/completions":
            self._chat_completions(req)
            return
        _send_json(self, 404, {"error": "not found"})

    def _ensure_model(self, model: Optional[str], profile: Optional[str]) -> None:
        try:
            model_id = resolve_model(
                model=model,
                profile=profile or (_CONFIG.default_profile or DEFAULT_PROFILE_ID),
            )
        except KeyError as e:
            raise RuntimeError(str(e)) from e
        runtime.load(model_id)

    def _generate_simple(self, req: dict[str, Any]) -> None:
        try:
            prompt = req.get("prompt") or ""
            if not prompt:
                _send_json(self, 400, {"error": "prompt required"})
                return
            merged = _merge_request(req)
            self._ensure_model(merged["model"], merged["profile"])
            result = runtime.generate(prompt, **merged["kwargs"])
            _log_generate("generate", req.get("preset"), result.stats)
            _send_json(
                self,
                200,
                {
                    "ok": True,
                    "profile": merged["profile"],
                    "model": merged["model"] or runtime.model_id,
                    **result.as_dict(),
                },
            )
        except BusyError as e:
            _send_json(self, 503, {"ok": False, "error": str(e), "code": "busy"})
        except ContextBudgetError as e:
            _send_json(self, 400, {"ok": False, **e.as_dict()})
        except KeyError as e:
            _send_json(self, 400, {"ok": False, "error": str(e)})
        except ValueError as e:
            _send_json(self, 400, {"ok": False, "error": str(e)})
        except Exception as e:  # noqa: BLE001
            _send_json(self, 500, {"ok": False, "error": str(e)})

    def _chat_completions(self, req: dict[str, Any]) -> None:
        try:
            messages = req.get("messages") or []
            if not messages:
                _send_json(self, 400, {"error": "messages required"})
                return
            merged = _merge_request(req)
            self._ensure_model(merged["model"], merged["profile"])
            kwargs = merged["kwargs"]
            stream = bool(req.get("stream") or False)

            prompt = ""
            for m in messages:
                if m.get("role") == "user":
                    prompt = str(m.get("content") or "")

            if stream:
                self._chat_stream(messages, prompt, kwargs, preset=req.get("preset"))
                return

            result = runtime.generate(prompt, messages=messages, **kwargs)
            _log_generate("chat", req.get("preset"), result.stats)
            _send_json(
                self,
                200,
                {
                    "id": f"ozek-{uuid.uuid4().hex[:12]}",
                    "object": "chat.completion",
                    "model": runtime.model_id,
                    "profile": merged["profile"],
                    "choices": [
                        {
                            "index": 0,
                            "message": {
                                "role": "assistant",
                                "content": result.display_text,
                            },
                            "finish_reason": openai_finish_reason(
                                result.stats.finish_reason
                            ),
                        }
                    ],
                    "usage": {
                        "prompt_tokens": result.stats.prompt_tokens,
                        "completion_tokens": result.stats.generation_tokens,
                        "total_tokens": result.stats.prompt_tokens
                        + result.stats.generation_tokens,
                    },
                    "ozek_stats": result.stats.as_dict(),
                    "thinking": result.thinking,
                    "final": result.final,
                    "raw": result.text,
                    "parsed": result.parsed if result.response_format == "json" else None,
                    "parse_error": result.parse_error,
                },
            )
        except BusyError as e:
            _send_json(self, 503, {"error": str(e), "code": "busy"})
        except ContextBudgetError as e:
            _send_json(self, 400, e.as_dict())
        except KeyError as e:
            _send_json(self, 400, {"error": str(e)})
        except ValueError as e:
            _send_json(self, 400, {"error": str(e)})
        except Exception as e:  # noqa: BLE001
            _send_json(self, 500, {"error": str(e)})

    def _chat_stream(
        self,
        messages: list[dict[str, str]],
        prompt: str,
        kwargs: dict[str, Any],
        preset: Any = None,
    ) -> None:
        if runtime.busy:
            _send_json(self, 503, {"error": "runtime busy", "code": "busy"})
            return

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        # No Content-Length: closing marks end-of-stream for clients that read to EOF.
        self.send_header("Connection", "close")
        self.close_connection = True
        _cors_headers(self)
        self.end_headers()

        cid = f"ozek-{uuid.uuid4().hex[:12]}"
        try:
            for chunk in runtime.stream_tokens(
                prompt,
                messages=messages,
                **kwargs,
            ):
                payload = {
                    "id": cid,
                    "object": "chat.completion.chunk",
                    "model": runtime.model_id,
                    "choices": [
                        {
                            "index": 0,
                            "delta": {"content": chunk},
                            "finish_reason": None,
                        }
                    ],
                }
                data = f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
                self.wfile.write(data.encode("utf-8"))
                self.wfile.flush()
            ozek_fr = runtime.last_stream_finish or "eos"
            hist = runtime.history()
            if hist:
                h = hist[-1]
                log(
                    f"stream preset={preset or '-'} tokens={h['generation_tokens']} "
                    f"tps={h['generation_tps']} ttft={h['ttft_s']}s finish={ozek_fr}",
                    source="generate",
                    echo=False,
                )
            done = {
                "id": cid,
                "object": "chat.completion.chunk",
                "model": runtime.model_id,
                "choices": [
                    {
                        "index": 0,
                        "delta": {},
                        "finish_reason": openai_finish_reason(ozek_fr),
                    }
                ],
                "ozek_finish_reason": ozek_fr,
            }
            self.wfile.write(f"data: {json.dumps(done)}\n\n".encode("utf-8"))
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
        except BusyError as e:
            err = {"error": str(e), "code": "busy"}
            self.wfile.write(f"data: {json.dumps(err)}\n\n".encode("utf-8"))
        except Exception as e:  # noqa: BLE001
            err = {"error": str(e)}
            self.wfile.write(f"data: {json.dumps(err)}\n\n".encode("utf-8"))


def main(argv: list[str] | None = None) -> None:
    global _CONFIG, _UI_ENABLED, _ADMIN_TOKEN, _BIND_LOOPBACK

    p = argparse.ArgumentParser(description="Ozek local agent server (MLX)")
    p.add_argument("--config", default=None, help="path to ozek.yml")
    p.add_argument("--model", default=None, help="preload MLX / HF model id")
    p.add_argument(
        "--profile",
        default=None,
        help="preload named profile (see ozek profiles)",
    )
    p.add_argument("--host", default=None)
    p.add_argument("--port", type=int, default=None)
    p.add_argument(
        "--no-preload",
        action="store_true",
        help="do not load model until first request",
    )
    p.add_argument(
        "--no-ui",
        action="store_true",
        help="disable the web UI (/ui) and admin API (/api)",
    )
    p.add_argument(
        "--admin-token",
        default=os.environ.get("OZEK_ADMIN_TOKEN"),
        help="require this token for /api (needed when binding to a non-loopback host)",
    )
    p.add_argument("--open", action="store_true", help="open the web UI in the browser")
    args = p.parse_args(argv)

    _CONFIG = load_config(args.config)
    server_cfg = _CONFIG.server
    host = args.host or str(server_cfg.get("host") or "127.0.0.1")
    port = int(args.port if args.port is not None else server_cfg.get("port") or 8787)
    _UI_ENABLED = not args.no_ui
    _ADMIN_TOKEN = args.admin_token or None
    _BIND_LOOPBACK = host in _LOOPBACK_HOSTS

    if _CONFIG.path:
        log(f"config: {_CONFIG.path}")

    # Bind before loading a model: a taken port should fail fast, not after a 5 GB load.
    try:
        httpd = ThreadingHTTPServer((host, port), Handler)
    except OSError as e:
        if e.errno != errno.EADDRINUSE:
            raise
        print(
            f"error: port {port} on {host} is already in use (another ozek-server?).\n"
            f"See what holds it: lsof -nP -iTCP:{port} -sTCP:LISTEN\n"
            f"Stop it, or pick another port: ozek-server --port {port + 1}",
            file=sys.stderr,
        )
        raise SystemExit(1) from None

    def _shutdown() -> None:
        log("shutting down ...")
        for j in jobs.active():
            jobs.cancel(j.id)
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    # `kill` sends SIGTERM: stop cleanly and cancel download / convert subprocesses.
    signal.signal(signal.SIGTERM, lambda *_: _shutdown())

    # First run (only the bundled example config): don't pull a default model from the
    # Hub unasked; the UI offers "Add model" instead. /v1 still loads lazily on demand.
    explicit = bool(args.model or args.profile)
    first_run = _UI_ENABLED and is_example(_CONFIG.path) and not explicit
    # With the UI, preload only a model the config actually names (no silent Qwen fallback).
    no_default = _UI_ENABLED and not (explicit or _CONFIG.default_model or _CONFIG.default_profile)

    preload_id: Optional[str] = None
    if first_run and not args.no_preload:
        log("no personal config yet — add a model in the web UI (or run: ozek init)")
    elif no_default and not args.no_preload:
        log("no default_model in config — load a preset from the web UI")
    elif not args.no_preload:
        model, profile = resolve_model_from_config(
            _CONFIG, model=args.model, profile=args.profile
        )
        preload_id = resolve_model(
            model=model,
            profile=profile or DEFAULT_PROFILE_ID,
        )
        if _UI_ENABLED:
            # Load in the background so the UI is reachable immediately.
            log(f"loading {preload_id} (background) ...")
            _ADMIN.dispatch("POST", "/api/runtime/load", "", {"model": preload_id})
        else:
            log(f"loading {preload_id} ...")
            secs = runtime.load(preload_id)
            log(f"loaded in {secs:.2f}s")

    log(f"Ozek listening on http://{host}:{port} (model={runtime.model_id or preload_id})")
    if _UI_ENABLED:
        ui_host = "127.0.0.1" if host in ("0.0.0.0", "::") else host
        log(f"Web UI: http://{ui_host}:{port}/ui/")
        if not _BIND_LOOPBACK and not _ADMIN_TOKEN:
            log("admin API disabled on non-loopback bind (pass --admin-token)", level="warn")
        if args.open:
            threading.Timer(0.5, webbrowser.open, args=(f"http://{ui_host}:{port}/ui/",)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nbye", flush=True)
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
