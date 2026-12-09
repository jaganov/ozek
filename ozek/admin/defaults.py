"""Suggest sane preset + conversion defaults for a model (pure, offline-testable).

Input is the ``inspect_dir`` / Hub description dict; output is a preset body the
user edits in the UI before it is written to ``ozek.yml``.
"""

from __future__ import annotations

import re
from typing import Any, Optional

GB = 1024**3
# macOS lets the GPU wire roughly this share of unified memory by default.
GPU_WIRED_SHARE = 0.75
OS_HEADROOM = 3 * GB


def slugify(name: str) -> str:
    base = name.rsplit("/", 1)[-1]
    s = re.sub(r"[^a-z0-9]+", "-", base.lower()).strip("-")
    s = re.sub(r"-mlx$", "", s)
    return s or "model"


def memory_fit(size_bytes: Optional[int], total_memory: int) -> dict[str, Any]:
    if not size_bytes or not total_memory:
        return {"level": "unknown", "ram_estimate": None, "budget": None}
    ram = int(size_bytes * 1.15)
    budget = int(total_memory * GPU_WIRED_SHARE)
    if ram > budget:
        level = "too_big"
    elif ram > budget - OS_HEADROOM:
        level = "tight"
    else:
        level = "ok"
    return {"level": level, "ram_estimate": ram, "budget": budget}


def suggest_max_context(info: dict[str, Any], total_memory: int) -> Optional[int]:
    ctx = info.get("context_length")
    kv = info.get("kv_bytes_per_token")
    size = info.get("size_bytes") or 0
    if not kv or not total_memory:
        return min(int(ctx), 8192) if ctx else None
    free = total_memory * GPU_WIRED_SHARE - size * 1.15 - OS_HEADROOM
    if free <= 0:
        return 2048
    tokens = int(free / kv)
    if ctx:
        tokens = min(tokens, int(ctx))
    tokens = min(tokens, 32768)
    # round down to a multiple of 1024
    return max(2048, (tokens // 1024) * 1024)


def _num(v: Any) -> Optional[float]:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    return None


def suggest_preset(
    info: dict[str, Any],
    *,
    model_ref: str,
    total_memory: int = 0,
) -> dict[str, Any]:
    """Return ``{"name", "preset", "notes", "fit"}`` for a model description."""
    gen = info.get("generation_config") or {}
    thinking = bool(info.get("thinking"))
    harmony = bool(info.get("harmony"))
    notes: list[str] = []
    preset: dict[str, Any] = {"model": model_ref}

    do_sample = gen.get("do_sample")
    temp = _num(gen.get("temperature"))
    if do_sample is False:
        preset["temperature"] = 0.0
        notes.append("generation_config: do_sample=false → greedy (temperature 0).")
    elif temp is not None:
        preset["temperature"] = round(temp, 3)
        notes.append("temperature from generation_config.json.")
    else:
        preset["temperature"] = 0.6 if thinking else 0.7

    top_p = _num(gen.get("top_p"))
    if top_p is not None and 0 < top_p <= 1:
        preset["top_p"] = round(top_p, 3)
    elif preset["temperature"] > 0:
        preset["top_p"] = 0.95 if thinking else 0.9
    top_k = _num(gen.get("top_k"))
    if top_k is not None and top_k > 0:
        preset["top_k"] = int(top_k)
    min_p = _num(gen.get("min_p"))
    if min_p is not None and min_p > 0:
        preset["min_p"] = round(min_p, 3)
    rp = _num(gen.get("repetition_penalty"))
    if rp is not None and rp != 1.0:
        preset["repetition_penalty"] = round(rp, 3)

    preset["max_tokens"] = 1024 if thinking else 512
    if harmony:
        preset["final_only"] = True
        preset["reasoning_effort"] = "low"
        preset["stop_after_final"] = True
        notes.append(
            "Harmony channels detected: final answer only, reasoning_effort=low, "
            "stop decode when the final channel closes."
        )
    elif thinking:
        preset["think"] = False
        preset["final_only"] = True
        notes.append("Thinking template detected: think=false by default (set true for CoT).")

    ctx = suggest_max_context(info, total_memory)
    if ctx:
        preset["max_context_tokens"] = ctx
        notes.append(f"max_context_tokens={ctx} sized to fit KV cache in memory.")

    fit = memory_fit(info.get("size_bytes"), total_memory)
    if fit["level"] == "too_big":
        notes.append("Model likely does not fit in GPU memory — pick a smaller quant.")
    elif fit["level"] == "tight":
        notes.append("Memory is tight — close other apps or use a smaller quant.")
    return {
        "name": slugify(info.get("name") or model_ref),
        "preset": preset,
        "notes": notes,
        "fit": fit,
    }


def suggest_conversion(info: dict[str, Any], total_memory: int = 0) -> dict[str, Any]:
    """Default quantization for converting an HF checkpoint to MLX."""
    params = info.get("params")
    size = info.get("size_bytes") or 0
    if not params and size:
        # bf16/fp16 → 2 bytes per param
        params = size // 2
    est = {}
    if params:
        for label, bpw in (("4bit", 4.5), ("mixed_3_6", 4.13), ("6bit", 6.5), ("8bit", 8.5), ("bf16", 16)):
            est[label] = int(params * bpw / 8)
    bits = 4
    if est and total_memory:
        budget = total_memory * GPU_WIRED_SHARE - OS_HEADROOM
        if est["8bit"] * 1.15 < budget * 0.5:
            bits = 8
    base = slugify(info.get("name") or "model")
    return {
        "q_bits": bits,
        "q_group_size": 64,
        "recipe": None,
        "dtype": None,
        "trust_remote_code": bool(info.get("custom_code")),
        "dest_name": f"{base}-{bits}bit-mlx",
        "estimates": est,
    }
