import os
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest

from services.face_detector import FaceDetector
from services.identity_consolidator import IdentityConsolidator
from services.model_registry import GIT_LFS_SIGNATURE, inspect_loaded_models


def test_missing_yunet_model_fails_loudly(tmp_path):
    missing = tmp_path / "missing_yunet.onnx"
    with pytest.raises(RuntimeError, match="not found"):
        FaceDetector(model_path=str(missing))


def test_missing_sface_model_fails_loudly(tmp_path):
    missing_sface = tmp_path / "missing_sface.onnx"
    with pytest.raises(RuntimeError, match="not found"):
        IdentityConsolidator(sface_model_path=str(missing_sface))


def test_git_lfs_pointer_rejected_loudly(tmp_path):
    lfs_yunet = tmp_path / "face_detection_yunet.onnx"
    lfs_yunet.write_bytes(
        GIT_LFS_SIGNATURE + b"\noid sha256:0000000000000000\nsize 232589\n"
    )
    with pytest.raises(RuntimeError, match="Git LFS pointer"):
        FaceDetector(model_path=str(lfs_yunet))

    lfs_sface = tmp_path / "face_recognition_sface.onnx"
    lfs_sface.write_bytes(
        GIT_LFS_SIGNATURE + b"\noid sha256:0000000000000000\nsize 38696353\n"
    )
    with pytest.raises(RuntimeError, match="Git LFS pointer"):
        IdentityConsolidator(sface_model_path=str(lfs_sface))


def test_truncated_model_rejected_loudly(tmp_path):
    bad_yunet = tmp_path / "bad_yunet.onnx"
    bad_yunet.write_bytes(b"not a real onnx binary")
    with pytest.raises(RuntimeError, match="too small"):
        FaceDetector(model_path=str(bad_yunet))


def test_health_endpoint_reports_loaded_models(client):
    resp = client.get("/api/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["models_ready"] is True
    loaded = data["loaded_models"]
    assert loaded["face_detector"]["loaded"] is True
    assert loaded["face_detector"]["release"] == "2023mar"
    assert loaded["face_recognizer"]["loaded"] is True
    assert loaded["face_recognizer"]["release"] == "2021dec"
    assert loaded["person_detector"]["loaded"] is True


def test_health_endpoint_fails_loudly_when_model_missing(client, tmp_path):
    missing = tmp_path / "missing.onnx"
    broken_report = inspect_loaded_models(yunet_path=str(missing))
    assert broken_report["ready"] is False
    assert "face_detector" in broken_report["errors"]

    with patch("main.inspect_loaded_models", return_value=broken_report):
        resp = client.get("/api/health")
        assert resp.status_code == 503
        data = resp.json()
        assert data["models_ready"] is False
        assert "face_detector" in data["errors"]
