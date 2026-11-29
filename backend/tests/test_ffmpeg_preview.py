import os
import subprocess
import cv2
import numpy as np
from fastapi.testclient import TestClient

import main as main_mod
from services.ffmpeg_service import FFmpegService


def _make_mpeg4_video(path: str, width: int = 320, height: int = 240, frames: int = 10) -> None:
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    writer = cv2.VideoWriter(path, fourcc, 10.0, (width, height))
    assert writer.isOpened()
    for i in range(frames):
        frame = np.full((height, width, 3), 40 + (i * 5) % 100, dtype=np.uint8)
        writer.write(frame)
    writer.release()


def test_ffmpeg_preview_outputs_h264_main_yuv420p(tmp_path):
    src = str(tmp_path / "raw_mpeg4.mp4")
    dst = str(tmp_path / "preview.mp4")
    _make_mpeg4_video(src)

    res = FFmpegService.ensure_browser_preview(src, dst, timeout_sec=60)
    assert res["transcoded"] is True
    assert os.path.exists(dst)
    probe = res["probe"]
    assert probe["codec"] == "h264"
    assert probe["pix_fmt"] == "yuv420p"
    assert probe["browser_playable"] is True

    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=profile", "-of", "csv=p=0", dst],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0
    assert "Main" in proc.stdout


def test_prepare_preview_updates_processing_task_url(tmp_path, monkeypatch):
    tid = "prevtest1"
    uploads_dir = tmp_path / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)
    src = str(uploads_dir / f"{tid}_raw.mp4")
    _make_mpeg4_video(src)

    monkeypatch.setattr(main_mod, "UPLOADS_DIR", str(uploads_dir))
    main_mod.TASKS[tid] = {
        "task_id": tid,
        "filename": "raw.mp4",
        "video_url": f"/uploads/{tid}_raw.mp4",
        "preview_ready": False,
        "status": "processing",
        "progress": 10.0,
    }
    try:
        res = main_mod._prepare_preview_for_task(tid, src)
        assert res["transcoded"] is True
        assert main_mod.TASKS[tid]["preview_ready"] is True
        assert main_mod.TASKS[tid]["video_url"] == f"/uploads/{tid}_preview.mp4"
    finally:
        main_mod.TASKS.pop(tid, None)


def test_transcode_preview_endpoint_works_for_history_clip(tmp_path, monkeypatch):
    tid = "histprev1"
    uploads_dir = tmp_path / "uploads"
    results_dir = tmp_path / "results" / tid
    uploads_dir.mkdir(parents=True, exist_ok=True)
    results_dir.mkdir(parents=True, exist_ok=True)

    src = str(uploads_dir / f"{tid}_legacy.mp4")
    _make_mpeg4_video(src)

    monkeypatch.setattr(main_mod, "UPLOADS_DIR", str(uploads_dir))
    monkeypatch.setattr(main_mod, "RESULTS_DIR", str(tmp_path / "results"))

    client = TestClient(main_mod.app)
    resp = client.post(f"/api/tasks/{tid}/transcode-preview")
    assert resp.status_code == 200
    body = resp.json()
    assert body["video_url"] == f"/uploads/{tid}_preview.mp4"
    assert body["ffmpeg"]["transcoded"] is True
    assert body["ffmpeg"]["preview_codec"] == "h264"
    assert (uploads_dir / f"{tid}_preview.mp4").exists()
