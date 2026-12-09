"""Subprocess entry for long admin jobs (killable without touching the server).

    python -m ozek.admin.worker download '{"repo_id": ..., "local_dir": ...}'
"""

from __future__ import annotations

import json
import os
import sys


def download(args: dict) -> None:
    from huggingface_hub import snapshot_download

    print(f"[ozek] downloading {args['repo_id']} → {args['local_dir']}", flush=True)
    path = snapshot_download(
        repo_id=args["repo_id"],
        revision=args.get("revision"),
        local_dir=args["local_dir"],
        allow_patterns=args.get("allow_patterns"),
        ignore_patterns=args.get("ignore_patterns"),
        max_workers=int(args.get("max_workers") or 8),
    )
    print(f"[ozek] done: {path}", flush=True)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: python -m ozek.admin.worker <download> '<json>'", file=sys.stderr)
        return 2
    cmd, raw = argv
    args = json.loads(raw)
    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
    # Xet stages chunks outside local_dir, which hides byte progress from the
    # UI poller; plain HTTP writes *.incomplete files in place.
    if not os.environ.get("OZEK_USE_XET"):
        os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
    if cmd == "download":
        download(args)
        return 0
    print(f"unknown command {cmd!r}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
