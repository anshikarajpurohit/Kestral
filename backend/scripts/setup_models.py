"""
Kestral AI — Official OpenCV Zoo Model Setup Script.

Downloads YuNet (2023mar) and SFace (2021dec) ONNX models into backend/models/,
rejecting Git LFS pointer files by checking file headers, byte sizes, and loading
each model directly via OpenCV.
"""

import argparse
import os
import sys
import urllib.request
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from services.model_registry import (  # noqa: E402
    DEFAULT_MODELS_DIR,
    GIT_LFS_SIGNATURE,
    OPENCV_ZOO_MODELS,
    load_and_verify_sface,
    load_and_verify_yunet,
)


def download_file(url: str, dest_path: Path, min_bytes: int) -> None:
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest_path.with_suffix(".onnx.tmp")
    if tmp_path.exists():
        tmp_path.unlink()

    print(f"[setup_models] Downloading {url} -> {dest_path}")
    req = urllib.request.Request(url, headers={"User-Agent": "Kestral-Model-Setup/2.0"})
    with urllib.request.urlopen(req, timeout=120) as resp, open(tmp_path, "wb") as out:
        first_chunk = resp.read(65536)
        if not first_chunk:
            raise RuntimeError(f"Empty response from {url}")
        if first_chunk.lstrip().startswith(GIT_LFS_SIGNATURE):
            raise RuntimeError(
                f"Downloaded payload from {url} is a Git LFS pointer, not an ONNX binary."
            )
        out.write(first_chunk)
        while True:
            chunk = resp.read(1024 * 256)
            if not chunk:
                break
            out.write(chunk)

    size = tmp_path.stat().st_size
    if size < min_bytes:
        tmp_path.unlink(missing_ok=True)
        raise RuntimeError(
            f"Downloaded file {dest_path.name} is too small ({size} bytes < {min_bytes} bytes)."
        )

    os.replace(tmp_path, dest_path)


def verify_model(model_key: str, model_path: Path) -> dict:
    if model_key == "yunet":
        _, meta = load_and_verify_yunet(str(model_path))
        return meta
    if model_key == "sface":
        _, meta = load_and_verify_sface(str(model_path))
        return meta
    raise ValueError(f"Unknown model key: {model_key}")


def setup_models(models_dir: Path = DEFAULT_MODELS_DIR, force: bool = False, verify_only: bool = False) -> dict:
    results = {}
    for key, spec in OPENCV_ZOO_MODELS.items():
        target = models_dir / spec["filename"]
        needs_download = force
        if not needs_download:
            try:
                meta = verify_model(key, target)
                print(f"[setup_models] Verified existing {spec['filename']}: {meta['size_bytes']} bytes, sha256={meta['sha256'][:12]}...")
                results[key] = meta
                continue
            except Exception as exc:
                if verify_only:
                    raise RuntimeError(f"Model verification failed for {spec['filename']}: {exc}") from exc
                print(f"[setup_models] {spec['filename']} needs download ({exc})")
                needs_download = True

        if verify_only:
            raise RuntimeError(f"Model {spec['filename']} is missing or invalid in verify-only mode.")

        if needs_download:
            download_file(spec["url"], target, spec["min_bytes"])
            meta = verify_model(key, target)
            print(f"[setup_models] Verified downloaded {spec['filename']}: {meta['size_bytes']} bytes, sha256={meta['sha256'][:12]}...")
            results[key] = meta

    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Download and verify Kestral OpenCV Zoo models.")
    parser.add_argument("--models-dir", type=Path, default=DEFAULT_MODELS_DIR, help="Target models directory")
    parser.add_argument("--force", action="store_true", help="Force re-download even if valid models exist")
    parser.add_argument("--verify-only", action="store_true", help="Verify existing models without downloading")
    args = parser.parse_args()

    try:
        setup_models(models_dir=args.models_dir, force=args.force, verify_only=args.verify_only)
        print("[setup_models] All required OpenCV Zoo models are ready.")
        return 0
    except Exception as exc:
        print(f"[setup_models] ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
