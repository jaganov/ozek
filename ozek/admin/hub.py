"""Hugging Face Hub helpers: parse links, search, describe a repo, plan downloads."""

from __future__ import annotations

import fnmatch
import json
import os
import re
import urllib.error
import urllib.request
from typing import Any, Optional

from .models import arch_supported, context_length, describe_template, kv_bytes_per_token, quant_info

REPO_RE = re.compile(r"^[A-Za-z0-9][\w.\-]*/[\w.\-]+$")

# Never needed for MLX conversion / loading.
ALWAYS_IGNORE = [
    "*.gguf",
    "*.onnx",
    "*.onnx_data",
    "onnx/*",
    "*.msgpack",
    "*.h5",
    "*.ot",
    "*.tflite",
    "*.mlmodel",
    "coreml/*",
    "original/*",
    "*.pdparams",
    "openvino/*",
]


def parse_repo_ref(ref: str) -> tuple[str, Optional[str]]:
    """``https://huggingface.co/org/name/tree/rev`` | ``hf.co/org/name`` | ``org/name`` → (repo_id, revision)."""
    s = (ref or "").strip()
    if not s:
        raise ValueError("empty model reference")
    s = re.sub(r"^https?://", "", s)
    s = re.sub(r"^(www\.)?(huggingface\.co|hf\.co)/", "", s)
    s = s.split("?", 1)[0].split("#", 1)[0].strip("/")
    if s.startswith("models/"):
        s = s[len("models/"):]
    parts = s.split("/")
    if len(parts) < 2:
        raise ValueError(f"not a Hugging Face repo id or link: {ref!r}")
    repo_id = "/".join(parts[:2])
    revision = None
    if len(parts) >= 4 and parts[2] in ("tree", "blob", "resolve"):
        revision = parts[3]
    if not REPO_RE.match(repo_id):
        raise ValueError(f"not a Hugging Face repo id or link: {ref!r}")
    return repo_id, revision


def _api():
    from huggingface_hub import HfApi

    return HfApi()


def _token() -> Optional[str]:
    try:
        from huggingface_hub import get_token

        return get_token()
    except Exception:  # noqa: BLE001
        return os.environ.get("HF_TOKEN")


def _endpoint() -> str:
    return os.environ.get("HF_ENDPOINT", "https://huggingface.co").rstrip("/")


def fetch_text(repo_id: str, filename: str, revision: Optional[str] = None, *, limit: int = 2_000_000) -> Optional[str]:
    """Fetch a small text file without touching the HF cache."""
    url = f"{_endpoint()}/{repo_id}/resolve/{revision or 'main'}/{filename}"
    try:
        # huggingface_hub's session carries certifi + token (python.org builds
        # often lack system CA certs for urllib).
        from huggingface_hub.utils import build_hf_headers, get_session

        session = get_session()
        try:
            r = session.get(url, headers=build_hf_headers(), follow_redirects=True, timeout=15)
        except TypeError:  # requests-based huggingface_hub < 1.0
            r = session.get(url, headers=build_hf_headers(), timeout=15)
        if r.status_code != 200:
            return None
        return r.text[:limit]
    except ImportError:
        pass
    except Exception:  # noqa: BLE001
        return None
    req = urllib.request.Request(url, headers={"User-Agent": "ozek-webui"})
    tok = _token()
    if tok:
        req.add_header("Authorization", f"Bearer {tok}")
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.read(limit).decode("utf-8", errors="replace")
    except (urllib.error.URLError, TimeoutError, OSError):
        return None


def fetch_json(repo_id: str, filename: str, revision: Optional[str] = None) -> dict[str, Any]:
    raw = fetch_text(repo_id, filename, revision)
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def _is_mlx(tags: list[str], library: Optional[str], repo_id: str) -> bool:
    return library == "mlx" or "mlx" in tags or repo_id.startswith("mlx-community/")


def search(
    query: str = "",
    *,
    mlx_only: bool = True,
    author: Optional[str] = None,
    sort: str = "downloads",
    limit: int = 30,
    pipeline_tag: Optional[str] = "text-generation",
) -> list[dict[str, Any]]:
    api = _api()
    kwargs: dict[str, Any] = {
        "search": query or None,
        "author": author or None,
        "sort": sort if sort in ("downloads", "likes", "last_modified", "trending_score", "created_at") else "downloads",
        "limit": max(1, min(int(limit), 100)),
        "expand": ["downloads", "likes", "lastModified", "tags", "library_name", "pipeline_tag", "gated"],
    }
    if pipeline_tag:
        kwargs["pipeline_tag"] = pipeline_tag
    if mlx_only:
        kwargs["filter"] = "mlx"
    out = []
    for m in api.list_models(**kwargs):
        tags = list(m.tags or [])
        lm = getattr(m, "last_modified", None)
        out.append(
            {
                "id": m.id,
                "downloads": getattr(m, "downloads", None),
                "likes": getattr(m, "likes", None),
                "last_modified": lm.isoformat() if lm else None,
                "library_name": getattr(m, "library_name", None),
                "pipeline_tag": getattr(m, "pipeline_tag", None),
                "gated": getattr(m, "gated", None),
                "is_mlx": _is_mlx(tags, getattr(m, "library_name", None), m.id),
                "quant": _quant_from_name(m.id),
                "tags": [t for t in tags if ":" not in t][:12],
            }
        )
    return out


def _quant_from_name(repo_id: str) -> Optional[str]:
    m = re.search(r"(\d+)[-_]?bit|bf16|fp16|mxfp4|mixed[_-]?\d[_-]\d", repo_id, re.I)
    return m.group(0).lower() if m else None


def plan_files(files: list[dict[str, Any]], fmt: str) -> dict[str, Any]:
    """Pick allow/ignore patterns so we only download what MLX needs."""
    names = [f["name"] for f in files]
    ignore = list(ALWAYS_IGNORE)
    has_st = any(n.endswith(".safetensors") for n in names)
    if has_st:
        ignore += ["*.bin", "*.pt", "*.pth"]
    if fmt == "gguf":
        ignore = [p for p in ignore if p != "*.gguf"]
    selected = [
        f for f in files
        if not any(fnmatch.fnmatch(f["name"], pat) for pat in ignore)
    ]
    return {
        "ignore_patterns": ignore,
        "files": selected,
        "total_bytes": sum(int(f.get("size") or 0) for f in selected),
        "skipped": len(files) - len(selected),
    }


def describe_repo(ref: str) -> dict[str, Any]:
    """Hub metadata in the same shape as ``models.inspect_dir`` (+ hub fields)."""
    repo_id, revision = parse_repo_ref(ref)
    api = _api()
    info = api.model_info(repo_id, revision=revision, files_metadata=True)
    files = [
        {"name": s.rfilename, "size": int(getattr(s, "size", 0) or 0)}
        for s in (info.siblings or [])
    ]
    names = [f["name"] for f in files]
    tags = list(info.tags or [])
    library = getattr(info, "library_name", None)
    cfg = fetch_json(repo_id, "config.json", revision) if "config.json" in names else {}
    gen = fetch_json(repo_id, "generation_config.json", revision) if "generation_config.json" in names else {}
    tpl = ""
    if "chat_template.jinja" in names:
        tpl = fetch_text(repo_id, "chat_template.jinja", revision) or ""
    elif "tokenizer_config.json" in names:
        tc = fetch_json(repo_id, "tokenizer_config.json", revision)
        raw_tpl = tc.get("chat_template")
        tpl = json.dumps(raw_tpl) if isinstance(raw_tpl, list) else str(raw_tpl or "")

    has_st = any(n.endswith(".safetensors") for n in names)
    has_gguf = any(n.endswith(".gguf") for n in names)
    quant = quant_info(cfg)
    if _is_mlx(tags, library, repo_id) or (quant and quant["kind"] == "mlx"):
        fmt = "mlx"
    elif has_st or any(n.endswith((".bin", ".pt", ".pth")) for n in names):
        fmt = "hf"
    elif has_gguf:
        fmt = "gguf"
    else:
        fmt = "unknown"
    model_type = cfg.get("model_type") or (cfg.get("text_config") or {}).get("model_type")
    supported = arch_supported(model_type)
    plan = plan_files(files, fmt)
    st_info = getattr(info, "safetensors", None)
    params = getattr(st_info, "total", None) if st_info else None
    card = getattr(info, "card_data", None)
    license_ = None
    if card is not None:
        license_ = getattr(card, "license", None) or (card.get("license") if hasattr(card, "get") else None)
    lm = getattr(info, "last_modified", None)
    return {
        "name": repo_id,
        "repo_id": repo_id,
        "revision": revision or getattr(info, "sha", None),
        "url": f"{_endpoint()}/{repo_id}",
        "format": fmt,
        "loadable": fmt == "mlx" or (fmt == "hf" and has_st and supported is True),
        "convertible": fmt == "hf" and supported is not False and bool(cfg),
        "model_type": model_type,
        "architectures": cfg.get("architectures"),
        "arch_supported": supported,
        "quant": quant,
        "dtype": cfg.get("torch_dtype") or cfg.get("dtype"),
        "params": params,
        "context_length": context_length(cfg),
        "kv_bytes_per_token": kv_bytes_per_token(cfg),
        "size_bytes": plan["total_bytes"],
        "generation_config": gen,
        "custom_code": any(n.endswith(".py") for n in names) or "auto_map" in cfg,
        "tags": [t for t in tags if ":" not in t][:20],
        "license": license_,
        "gated": getattr(info, "gated", None),
        "downloads": getattr(info, "downloads", None),
        "likes": getattr(info, "likes", None),
        "last_modified": lm.isoformat() if lm else None,
        "pipeline_tag": getattr(info, "pipeline_tag", None),
        "library_name": library,
        "plan": plan,
        **describe_template(tpl, repo_id),
    }
