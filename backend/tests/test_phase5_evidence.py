import os
import cv2
import numpy as np
import pytest

from services.best_frame import BestFrameSelector
from services.face_quality import FaceQualityAssessor


def _make_face_crop(seed_val: int) -> np.ndarray:
    img = np.full((96, 96, 3), 70, dtype=np.uint8)
    cv2.ellipse(img, (48, 48), (32, 38), 0, 0, 360, (175, 155, 140), -1)
    cv2.circle(img, (34, 38), 6, (25, 25, 25), -1)
    cv2.circle(img, (62, 38), 6, (25, 25, 25), -1)
    cv2.line(img, (36, 70), (60, 70), (40, 40, 40), 3)
    cv2.putText(img, str(seed_val), (36, 56), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (20, 20, 20), 2)
    return img


def test_top_3_spaced_faces_and_clean_plus_annotated_frames(tmp_path):
    out_dir = tmp_path / "evidence_out"
    selector = BestFrameSelector(
        output_dir=str(out_dir),
        consolidate_identities=False,
        top_k_faces=3,
        min_time_spacing_sec=1.5,
    )

    frame_base = np.full((320, 480, 3), 60, dtype=np.uint8)
    cv2.rectangle(frame_base, (120, 40), (300, 300), (140, 120, 110), -1)

    # Candidates at t=0.0, t=0.4 (too close to 0.0), t=2.0, t=4.0, t=6.0
    samples = [
        (0, 0.0, 92.0),
        (4, 0.4, 91.0),   # within 1.5s of t=0.0 -> skipped in top-3 spaced selection
        (20, 2.0, 88.0),
        (40, 4.0, 84.0),
        (60, 6.0, 79.0),
    ]
    for fidx, ts, score in samples:
        crop = _make_face_crop(fidx)
        q = FaceQualityAssessor.assess_crop(crop, has_real_face=True, face_confidence=0.9)
        q["overall_score"] = score
        selector.update_track(
            track_id=1,
            frame_idx=fidx,
            timestamp_sec=ts,
            full_frame=frame_base,
            person_bbox=[120, 40, 300, 300],
            face_info={"bbox": [160, 60, 256, 156], "face_crop": crop, "confidence": 0.9},
            quality_metrics=q,
        )

    tracks = selector.finalize(relative_url_prefix="/results/test5")
    assert len(tracks) == 1
    t = tracks[0]

    # Top 3 spaced faces at 0.0, 2.0, 4.0
    assert len(t["top_faces"]) == 3
    ts_list = [tf["timestamp_sec"] for tf in t["top_faces"]]
    assert ts_list == [0.0, 2.0, 4.0]
    for tf in t["top_faces"]:
        assert os.path.exists(out_dir / os.path.basename(tf["face_image_url"]))
        assert len(tf["face_sha256"]) == 64

    # Both clean unannotated and annotated full frames exist with distinct SHA-256 hashes
    assert (out_dir / "track_1_full_clean.jpg").exists()
    assert (out_dir / "track_1_full.jpg").exists()
    assert len(t["clean_full_frame_sha256"]) == 64
    assert len(t["full_frame_sha256"]) == 64
    assert t["clean_full_frame_sha256"] != t["full_frame_sha256"]

    # Clean frame pixels are unannotated (match original frame_base exactly aside from JPEG encoding)
    clean_img = cv2.imread(str(out_dir / "track_1_full_clean.jpg"))
    annot_img = cv2.imread(str(out_dir / "track_1_full.jpg"))
    assert float(np.mean(np.abs(clean_img.astype(np.float32) - annot_img.astype(np.float32)))) > 0.5


def test_main_db_sync_maps_real_quality_and_top_faces(tmp_path, monkeypatch):
    import uuid
    import main as main_mod
    from app.models.face_evidence import FaceEvidence
    import app.database.session as db_session_mod
    import app.repositories.evidence_repository as ev_repo_mod

    vid_path = tmp_path / "sync_test.mp4"
    vid_path.write_bytes(b"fake-video-bytes")
    out_dir = tmp_path / "results_sync"
    out_dir.mkdir(parents=True, exist_ok=True)

    fake_results = {
        "metadata": {"duration_seconds": 12.0, "fps": 25.0, "resolution": "640x480"},
        "integrity": {"original_video": {"sha256": "c" * 64}},
        "tracks": [
            {
                "track_id": 1,
                "first_seen_time": 1.0,
                "last_seen_time": 5.0,
                "total_detections": 10,
                "crop_url": "/results/sync1/track_1_face.jpg",
                "full_frame_url": "/results/sync1/track_1_full.jpg",
                "clean_full_frame_url": "/results/sync1/track_1_full_clean.jpg",
                "face_sha256": "a" * 64,
                "full_frame_sha256": "f" * 64,
                "clean_full_frame_sha256": "b" * 64,
                "best_score": 87.3,
                "face_confidence": 0.94,
                "quality": {
                    "overall_score": 87.3,
                    "grade": "B+",
                    "sharpness": 91.2,
                    "brightness_score": 74.5,
                    "contrast_score": 68.0,
                    "crop_width": 96,
                    "crop_height": 96,
                    "sub_scores": {"detector_confidence": 94.0},
                },
                "top_faces": [
                    {
                        "rank": 1,
                        "score": 87.3,
                        "face_image_url": "/results/sync1/track_1_face.jpg",
                        "face_sha256": "a" * 64,
                    },
                    {
                        "rank": 2,
                        "score": 81.5,
                        "face_image_url": "/results/sync1/track_1_face_2.jpg",
                        "face_sha256": "d" * 64,
                        "face_confidence": 0.91,
                        "quality": {
                            "overall_score": 81.5,
                            "grade": "B",
                            "sharpness": 84.0,
                            "brightness_score": 72.0,
                            "contrast_score": 65.0,
                            "crop_width": 90,
                            "crop_height": 92,
                        },
                    },
                ],
            }
        ],
        "events": [],
    }

    class FakeProcessor:
        def __init__(self, *args, **kwargs):
            pass

        def process_video(self, **kwargs):
            return fake_results

    added_objs = []

    class FakeQuery:
        def filter(self, *args, **kwargs):
            return self

        def first(self):
            return None

    class FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def query(self, model):
            return FakeQuery()

        def add(self, obj):
            if getattr(obj, "video_id", None) is None and hasattr(obj, "filename"):
                obj.video_id = uuid.uuid4()
            if getattr(obj, "track_id", None) is None and hasattr(obj, "person_number"):
                obj.track_id = uuid.uuid4()
            added_objs.append(obj)

        def flush(self):
            pass

        def commit(self):
            pass

        def rollback(self):
            pass

    promoted = []

    class FakeEvidenceRepo:
        def __init__(self, db):
            self.db = db

        def promote_candidate_if_best(self, ev):
            ev.is_best = True
            promoted.append(ev)

    monkeypatch.setattr(main_mod, "VideoProcessor", FakeProcessor)
    monkeypatch.setattr(
        main_mod.FFmpegService,
        "ensure_browser_preview",
        staticmethod(lambda **kwargs: {"transcoded": False, "status": "ok"}),
    )
    monkeypatch.setattr(db_session_mod, "SessionLocal", lambda: FakeSession())
    monkeypatch.setattr(ev_repo_mod, "EvidenceRepository", FakeEvidenceRepo)

    main_mod.sync_process_video_wrapper("sync1", str(vid_path), str(out_dir))

    ev_rows = [o for o in added_objs if isinstance(o, FaceEvidence)]
    assert len(ev_rows) == 2
    primary, secondary = ev_rows
    assert primary.quality_score == pytest.approx(0.873, rel=1e-4)
    assert primary.sharpness == pytest.approx(91.2)
    assert primary.brightness == pytest.approx(74.5)
    assert primary.contrast == pytest.approx(68.0)
    assert primary.face_confidence == pytest.approx(0.94)
    assert primary.resolution == "96x96"
    assert primary.sha256_crop == "a" * 64
    assert primary.sha256_frame == "b" * 64
    assert primary.full_frame_path == "/results/sync1/track_1_full_clean.jpg"
    assert primary.is_best is True

    assert secondary.face_crop_path == "/results/sync1/track_1_face_2.jpg"
    assert secondary.quality_score == pytest.approx(0.815, rel=1e-4)
    assert secondary.face_confidence == pytest.approx(0.91)
    assert secondary.is_best is False

