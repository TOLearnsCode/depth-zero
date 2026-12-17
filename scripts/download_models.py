"""Pre-download the speech models for this Mac, backups included, so a backup model never
needs internet on a Sunday. Called by install_mac.sh as `download_models.py intel|intel-old|mlx`.
A model that fails to download only prints a warning; the exit code is always 0."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def fetch(engine: str, model: str) -> None:
    if engine == "mlx":
        from huggingface_hub import snapshot_download
        snapshot_download(model)
    else:
        from faster_whisper.utils import download_model
        download_model(model)


def main(argv: list[str], fetch=fetch) -> int:
    from app.transcribe import models_to_download

    kind = argv[0] if argv else "intel"
    for engine, model in models_to_download(kind):
        print(f"  {model} ...", flush=True)
        try:
            fetch(engine, model)
        except Exception as e:  # noqa: BLE001
            print(f"  warning: could not download {model} ({type(e).__name__}: {e}); continuing")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
