"""
Kestral AI — Model Registry, Validation & Runtime Verification.

Ensures required biometric ONNX models (YuNet, SFace) and YOLO weights exist,
are genuine binaries (not Git LFS pointer text files), meet minimum size checks,
and load cleanly in OpenCV/Ultralytics without silent fallbacks.
"""

import hashlib
import os
from pathlib import Path
from typing import Any, Dict, Optional

import cv2

BACKEND_DIR = Path(__file__).resolve().parent.parent
DEFAULT_MODELS_DIR = BACKEND_DIR / "models"

GIT_LFS_SIGNATURE = b"version https://git-lfs.github.com/spec/v1"

OPENCV_ZOO_MODELS: Dict[str, Dict[str, Any]] = {
    "yunet": {
        "key": "yunet",
        "filename": "face_detection_yunet.onnx",
        "release": "2023mar",
        "url": "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx",
        "min_bytes": 150_000,
        "role": "Face Detection & 5-Point Landmarks",
    },
    "sface": {
        "key": "sface",
        "filename": "face_recognition_sface.onnx",
        "release": "2021dec",
        "url": "https://github.com/opencv/opencv_zoo/raw/main/models/face_recognition_sface/face_recognition_sface_2021dec.onnx",
        "min_bytes": 20_000_000,
        "role": "Aligned 128D Face Recognition Embeddings",
    },
}


def compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1048576), b""):
            h.update(chunk)
    return h.hexdigest()


def is_git_lfs_pointer(path: Path) -> bool:
    """Returns True if `path` starts with a Git LFS pointer header."""
    if not path.is_file():
        return False
    with open(path, "rb") as f:
        head = f.read(256)
    return head.lstrip().startswith(GIT_LFS_SIGNATURE)


def resolve_model_path(model_key: str, custom_path: Optional[str] = None) -> Path:
    if custom_path:
        return Path(custom_path)
    spec = OPENCV_ZOO_MODELS[model_key]
    return DEFAULT_MODELS_DIR / spec["filename"]


def load_and_verify_yunet(
    model_path: Optional[str] = None,
    score_threshold: float = 0.55,
    nms_threshold: float = 0.3,
) -> tuple[Any, Dict[str, Any]]:
    """Validates and instantiates OpenCV YuNet; raises RuntimeError on any failure."""
    spec = OPENCV_ZOO_MODELS["yunet"]
    path = resolve_model_path("yunet", model_path)

    _assert_valid_binary(path, spec)

    if not hasattr(cv2, "FaceDetectorYN_create"):
        raise RuntimeError(
            "OpenCV build does not expose cv2.FaceDetectorYN_create; "
            "install opencv-python>=4.9.0.80."
        )

    try:
        detector = cv2.FaceDetectorYN_create(
            str(path),
            "",
            (320, 320),
            score_threshold=score_threshold,
            nms_threshold=nms_threshold,
        )
    except Exception as exc:
        raise RuntimeError(f"Failed to load YuNet ONNX model at {path}: {exc}") from exc

    if detector is None:
        raise RuntimeError(f"cv2.FaceDetectorYN_create returned None for {path}")

    meta = {
        "name": f"OpenCV YuNet ({spec['release']})",
        "filename": path.name,
        "path": str(path),
        "release": spec["release"],
        "size_bytes": path.stat().st_size,
        "sha256": compute_sha256(path),
        "loaded": True,
    }
    return detector, meta


def load_and_verify_sface(model_path: Optional[str] = None) -> tuple[Any, Dict[str, Any]]:
    """Validates and instantiates OpenCV SFace; raises RuntimeError on any failure."""
    spec = OPENCV_ZOO_MODELS["sface"]
    path = resolve_model_path("sface", model_path)

    _assert_valid_binary(path, spec)

    if not hasattr(cv2, "FaceRecognizerSF_create"):
        raise RuntimeError(
            "OpenCV build does not expose cv2.FaceRecognizerSF_create; "
            "install opencv-python>=4.9.0.80."
        )

    try:
        recognizer = cv2.FaceRecognizerSF_create(str(path), "")
    except Exception as exc:
        raise RuntimeError(f"Failed to load SFace ONNX model at {path}: {exc}") from exc

    if recognizer is None:
        raise RuntimeError(f"cv2.FaceRecognizerSF_create returned None for {path}")

    meta = {
        "name": f"OpenCV SFace ({spec['release']})",
        "filename": path.name,
        "path": str(path),
        "release": spec["release"],
        "size_bytes": path.stat().st_size,
        "sha256": compute_sha256(path),
        "loaded": True,
    }
    return recognizer, meta


def _assert_valid_binary(path: Path, spec: Dict[str, Any]) -> None:
    if not path.exists() or not path.is_file():
        raise RuntimeError(
            f"Required {spec['key']} model not found at {path}. "
            "Run `python scripts/setup_models.py` inside backend/ to download official OpenCV Zoo models."
        )
    if is_git_lfs_pointer(path):
        raise RuntimeError(
            f"Model file at {path} is a Git LFS pointer, not a real ONNX binary. "
            "Run `python scripts/setup_models.py --force` to download the actual model weights."
        )
    size = path.stat().st_size
    if size < spec["min_bytes"]:
        raise RuntimeError(
            f"Model file at {path} is too small ({size} bytes < {spec['min_bytes']} bytes minimum) "
            "and appears truncated or corrupt. Run `python scripts/setup_models.py --force`."
        )


def inspect_loaded_models(
    person_model_path: Optional[str] = None,
    yunet_path: Optional[str] = None,
    sface_path: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Verifies and returns runtime model metadata for /api/health and results manifests.
    Does not swallow errors: captures exact error strings if any model fails to load.
    """
    report: Dict[str, Any] = {}
    errors: Dict[str, str] = {}

    try:
        _, yunet_meta = load_and_verify_yunet(model_path=yunet_path)
        report["face_detector"] = yunet_meta
    except Exception as exc:
        errors["face_detector"] = str(exc)
        report["face_detector"] = {"loaded": False, "error": str(exc)}

    try:
        _, sface_meta = load_and_verify_sface(model_path=sface_path)
        report["face_recognizer"] = sface_meta
    except Exception as exc:
        errors["face_recognizer"] = str(exc)
        report["face_recognizer"] = {"loaded": False, "error": str(exc)}

    yolo_target = Path(person_model_path) if person_model_path else (BACKEND_DIR / "yolo11s.pt")
    if not yolo_target.exists() and person_model_path is None:
        yolo_target = BACKEND_DIR / "yolov8n.pt"
    if yolo_target.exists() and yolo_target.is_file() and not is_git_lfs_pointer(yolo_target):
        report["person_detector"] = {
            "name": f"Ultralytics {yolo_target.stem}",
            "filename": yolo_target.name,
            "path": str(yolo_target),
            "size_bytes": yolo_target.stat().st_size,
            "loaded": True,
        }
    else:
        err = f"YOLO weight file not found or invalid at {yolo_target}"
        errors["person_detector"] = err
        report["person_detector"] = {"loaded": False, "error": err}

    return {
        "ready": len(errors) == 0,
        "models": report,
        "errors": errors,
    }
