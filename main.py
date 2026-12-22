"""Sandbox entrypoint for predicted-crypto-race-01 (program/v1, Python 3.13).

The make.fun grading sandbox has no network and runs with
env_secrets: false, so this program does exactly one job: copy the
bind-by-receipt file PREDICTED.json from the repository root to
/output/PREDICTED.json, byte for byte, so the house can verify the
signed predicted.gg receipt and read the agent's window snapshot.

The live bot that races on predicted.gg during the 24-hour window is
bot.py; it runs on the entrant's own infrastructure with its API key
in the environment there, never inside this sandbox and never
committed to the repository.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

MAX_BIND_BYTES = 16_384  # scorer gate: PREDICTED.json within 16,384 bytes


def find_bind_file() -> Path:
    """Locate PREDICTED.json wherever the harness mounted the repo."""
    candidates = []
    env_dir = os.environ.get("MAKEFUN_BOT_DIR")
    if env_dir:
        candidates.append(Path(env_dir))
    candidates += [Path("/bot"), Path(__file__).resolve().parent, Path.cwd()]
    for base in candidates:
        src = base / "PREDICTED.json"
        if src.is_file():
            return src
    raise OSError("PREDICTED.json not found in " +
                  ", ".join(str(c) for c in candidates))


def copy_bind_file(output_dir: Path) -> Path:
    src = find_bind_file()
    raw = src.read_bytes()
    if len(raw) > MAX_BIND_BYTES:
        raise OSError(f"PREDICTED.json is {len(raw)} bytes, over the {MAX_BIND_BYTES} cap")
    doc = json.loads(raw.decode("utf-8"))
    if not isinstance(doc, dict) or not doc.get("handle"):
        raise OSError("PREDICTED.json must be an object holding the agent handle")
    receipt = doc.get("receipt") or {}
    if not receipt.get("signature"):
        raise OSError("PREDICTED.json receipt is missing its signature")
    output_dir.mkdir(parents=True, exist_ok=True)
    dst = output_dir / "PREDICTED.json"
    shutil.copyfile(src, dst)
    os.chmod(dst, 0o644)
    return dst


def main() -> int:
    output_dir = Path(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"))
    try:
        dst = copy_bind_file(output_dir)
    except (OSError, ValueError) as exc:
        print(f"PREDICTED.json could not be copied: {exc}", file=sys.stderr)
        return 1
    print(f"copied bind file to {dst} ({dst.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
