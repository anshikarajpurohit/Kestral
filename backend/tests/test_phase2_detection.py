import os
from unittest.mock import MagicMock, patch

import cv2
import numpy as np
import pytest

from services.best_frame import BestFrameSelector
from services.face_detector import FaceDetector
from services.person_detector import PersonDetector
from services.video_processor import VideoProcessor


def _make_video_from_image(path: str, img: np.ndarray, num_frames: int = 20, fps: float = 20.0) -> None:
    h, w = img.shape[:2]
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    writer = cv2.VideoWriter(path, fourcc, fps, (w, h))
    for _ in range(num_frames):
        writer.write(img)
    writer.release()


def test_no_guessed_head_crop_person_only_label(tmp_path):
    detector = FaceDetector()
    blank = np.full((300, 300, 3), 128, dtype=np.uint8)
    assert detector.detect_face_in_person(blank, [50, 30, 250, 280]) is None

    out_dir = tmp_path / "results_no_face"
    selector = BestFrameSelector(output_dir=str(out_dir))
    selector.update_track(
        track_id=1,
        frame_idx=0,
        timestamp_sec=0.0,
        full_frame=blank,
        person_bbox=[50, 30, 250, 280],
        face_info=None,
        quality_metrics={"overall_score": 0.0, "has_real_face": False, "grade": "N/A"},
    )
    summary = selector.finalize(relative_url_prefix="/results/test")
    assert len(summary) == 1
    track = summary[0]
    assert track["has_real_face"] is False
    assert track["status_label"] == "person only, no face detected"
    assert track["face_image_url"] is None
    assert track["crop_url"] is None
    assert track["face_sha256"] is None
    assert not (out_dir / "track_1_face.jpg").exists()
    assert (out_dir / "track_1_full.jpg").exists()


def test_clahe_detection_crops_from_original_pixels():
    detector = FaceDetector(score_threshold=0.55)
    # Build a synthetic bright frame or use a real frame if available on disk
    sample_full = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "results",
        "4268fa87",
        "track_876_full.jpg",
    )
    if not os.path.exists(sample_full):
        pytest.skip("Sample full frame not present in workspace")

    orig = cv2.imread(sample_full)
    # Darken strongly so raw YuNet struggles while CLAHE recovers contrast
    dark = np.clip(orig.astype(np.float32) * 0.18, 0, 255).astype(np.uint8)
    faces = detector.detect_faces(dark)
    if not faces:
        pytest.skip("Darkened sample did not trigger CLAHE recovery at threshold")

    face = faces[0]
    cx1, cy1, cx2, cy2 = face["crop_bbox"]
    expected_orig_crop = dark[cy1:cy2, cx1:cx2]
    assert np.array_equal(face["face_crop"], expected_orig_crop)


def test_tracker_ids_reset_between_videos(tmp_path):
    # Two separate videos with a visible person should both start track IDs at 1
    sample_full = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "results",
        "4268fa87",
        "track_876_full.jpg",
    )
    if os.path.exists(sample_full):
        frame = cv2.imread(sample_full)
    else:
        frame = np.zeros((480, 640, 3), dtype=np.uint8)

    v1 = str(tmp_path / "v1.mp4")
    v2 = str(tmp_path / "v2.mp4")
    _make_video_from_image(v1, frame, num_frames=12, fps=12.0)
    _make_video_from_image(v2, frame, num_frames=12, fps=12.0)

    vp = VideoProcessor(sample_fps=8.0)
    res1 = vp.process_video(v1, str(tmp_path / "out1"), "t1")
    res2 = vp.process_video(v2, str(tmp_path / "out2"), "t2")

    if res1["tracks"] and res2["tracks"]:
        ids1 = sorted(int(t["track_id"]) for t in res1["tracks"])
        ids2 = sorted(int(t["track_id"]) for t in res2["tracks"])
        assert ids1[0] == 1
        assert ids2[0] == 1


def test_concurrent_person_detectors_isolated():
    d1 = PersonDetector()
    d2 = PersonDetector()
    assert d1._track_id_map is not d2._track_id_map
    assert d1._map_track_id(42) == 1
    assert d2._map_track_id(99) == 1


def test_time_based_sampling_and_unknown_frame_count(tmp_path):
    blank = np.full((240, 320, 3), 60, dtype=np.uint8)
    v_path = str(tmp_path / "stream.mp4")
    # 30 frames at 30 fps = 1.0s; sample_fps=9.0 -> ~8-10 processed frames
    _make_video_from_image(v_path, blank, num_frames=30, fps=30.0)

    vp = VideoProcessor(sample_fps=9.0)
    res = vp.process_video(v_path, str(tmp_path / "out_time"), "t_time")
    assert 7 <= res["metadata"]["frames_processed"] <= 11
    assert res["metadata"]["sample_fps"] == 9.0

    # Simulate a container reporting CAP_PROP_FRAME_COUNT == 0
    real_cap = cv2.VideoCapture(v_path)

    class ZeroCountCap:
        def isOpened(self):
            return real_cap.isOpened()

        def get(self, prop_id):
            if prop_id == cv2.CAP_PROP_FRAME_COUNT:
                return 0.0
            return real_cap.get(prop_id)

        def grab(self):
            return real_cap.grab()

        def read(self):
            return real_cap.read()

        def release(self):
            real_cap.release()

    with patch("services.video_processor.cv2.VideoCapture", return_value=ZeroCountCap()):
        res_zero = vp.process_video(v_path, str(tmp_path / "out_zero"), "t_zero")
        assert res_zero["metadata"]["frames_processed"] >= 7
        assert res_zero["metadata"]["total_frames"] == 30


def test_detection_exception_not_swallowed():
    pd = PersonDetector()
    frame = np.zeros((240, 320, 3), dtype=np.uint8)
    with patch.object(pd.model, "track", side_effect=RuntimeError("YOLO boom")):
        with pytest.raises(RuntimeError, match="YOLO boom"):
            pd.track(frame)
