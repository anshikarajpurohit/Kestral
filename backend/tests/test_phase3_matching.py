import os
import cv2
import numpy as np
import pytest

from services.face_detector import FaceDetector
from services.identity_consolidator import IdentityConsolidator


BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_real_face(task_id: str, track_file: str):
    path = os.path.join(BACKEND_DIR, "results", task_id, track_file)
    if not os.path.exists(path):
        return None, None
    frame = cv2.imread(path)
    fd = FaceDetector()
    faces = fd.detect_faces(frame)
    if not faces:
        return None, None
    return frame, faces[0]


def test_two_different_people_at_same_spot_stay_separate():
    frame1, face1 = _load_real_face("4268fa87", "track_876_full.jpg")
    frame2, face2 = _load_real_face("4268fa87", "track_880_full.jpg")
    if frame1 is None or frame2 is None:
        pytest.skip("Sample face frames not found on disk")

    consolidator = IdentityConsolidator(face_sim_threshold=0.363)
    same_spot_bbox = [235, 100, 425, 470]

    tracks = {
        1: {
            "track_id": 1,
            "first_seen_frame": 10,
            "last_seen_frame": 50,
            "first_seen_time": 1.0,
            "last_seen_time": 5.0,
            "total_detections": 20,
            "best_score": 85.0,
            "best_has_real_face": True,
            "best_frame_idx": 30,
            "best_timestamp": 3.0,
            "best_person_bbox": same_spot_bbox,
            "best_face_bbox": face1["bbox"],
            "best_raw_yunet": face1["raw_yunet"],
            "best_quality": {"overall_score": 85.0},
            "best_full_frame": frame1,
            "best_face_crop": face1["face_crop"],
            "all_scores": [85.0],
        },
        2: {
            "track_id": 2,
            "first_seen_frame": 200,
            "last_seen_frame": 260,
            "first_seen_time": 20.0,
            "last_seen_time": 26.0,
            "total_detections": 20,
            "best_score": 84.0,
            "best_has_real_face": True,
            "best_frame_idx": 230,
            "best_timestamp": 23.0,
            "best_person_bbox": same_spot_bbox,
            "best_face_bbox": face2["bbox"],
            "best_raw_yunet": face2["raw_yunet"],
            "best_quality": {"overall_score": 84.0},
            "best_full_frame": frame2,
            "best_face_crop": face2["face_crop"],
            "all_scores": [84.0],
        },
    }

    consolidated = consolidator.consolidate_tracks(tracks)
    assert len(consolidated) == 2


def test_clothing_only_tracks_never_merged():
    consolidator = IdentityConsolidator()
    pink_frame = np.full((300, 300, 3), (180, 150, 240), dtype=np.uint8)
    tracks = {
        1: {
            "track_id": 1,
            "first_seen_frame": 0,
            "last_seen_frame": 40,
            "first_seen_time": 0.0,
            "last_seen_time": 4.0,
            "total_detections": 20,
            "best_score": 0.0,
            "best_has_real_face": False,
            "best_frame_idx": 20,
            "best_timestamp": 2.0,
            "best_person_bbox": [50, 40, 200, 280],
            "best_face_bbox": None,
            "best_quality": {"overall_score": 0.0},
            "best_full_frame": pink_frame,
            "best_face_crop": None,
            "all_scores": [0.0],
        },
        2: {
            "track_id": 2,
            "first_seen_frame": 100,
            "last_seen_frame": 140,
            "first_seen_time": 10.0,
            "last_seen_time": 14.0,
            "total_detections": 20,
            "best_score": 0.0,
            "best_has_real_face": False,
            "best_frame_idx": 120,
            "best_timestamp": 12.0,
            "best_person_bbox": [50, 40, 200, 280],
            "best_face_bbox": None,
            "best_quality": {"overall_score": 0.0},
            "best_full_frame": pink_frame,
            "best_face_crop": None,
            "all_scores": [0.0],
        },
    }
    consolidated = consolidator.consolidate_tracks(tracks)
    assert len(consolidated) == 2


def test_short_track_with_verified_face_not_dropped():
    frame1, face1 = _load_real_face("4268fa87", "track_876_full.jpg")
    frame2, face2 = _load_real_face("4268fa87", "track_880_full.jpg")
    if frame1 is None or frame2 is None:
        pytest.skip("Sample face frames not found on disk")

    consolidator = IdentityConsolidator(face_sim_threshold=0.99)  # prevent merging
    tracks = {
        1: {
            "track_id": 1,
            "first_seen_frame": 0,
            "last_seen_frame": 100,
            "first_seen_time": 0.0,
            "last_seen_time": 10.0,
            "total_detections": 50,
            "best_score": 85.0,
            "best_has_real_face": True,
            "best_frame_idx": 50,
            "best_timestamp": 5.0,
            "best_person_bbox": [235, 100, 425, 470],
            "best_face_bbox": face1["bbox"],
            "best_raw_yunet": face1["raw_yunet"],
            "best_quality": {"overall_score": 85.0},
            "best_full_frame": frame1,
            "best_face_crop": face1["face_crop"],
            "all_scores": [85.0],
        },
        2: {
            "track_id": 2,
            "first_seen_frame": 150,
            "last_seen_frame": 250,
            "first_seen_time": 15.0,
            "last_seen_time": 25.0,
            "total_detections": 50,
            "best_score": 84.0,
            "best_has_real_face": True,
            "best_frame_idx": 200,
            "best_timestamp": 20.0,
            "best_person_bbox": [235, 100, 425, 470],
            "best_face_bbox": face2["bbox"],
            "best_raw_yunet": face2["raw_yunet"],
            "best_quality": {"overall_score": 84.0},
            "best_full_frame": frame2,
            "best_face_crop": face2["face_crop"],
            "all_scores": [84.0],
        },
        3: {
            "track_id": 3,
            "first_seen_frame": 240,
            "last_seen_frame": 241,
            "first_seen_time": 24.0,
            "last_seen_time": 24.2,  # very short 0.2s track, 1 detection, WITH verified face (overlaps track 2)
            "total_detections": 1,
            "best_score": 80.0,
            "best_has_real_face": True,
            "best_frame_idx": 240,
            "best_timestamp": 24.0,
            "best_person_bbox": [235, 100, 425, 470],
            "best_face_bbox": face2["bbox"],
            "best_raw_yunet": face2["raw_yunet"],
            "best_quality": {"overall_score": 80.0},
            "best_full_frame": frame2,
            "best_face_crop": face2["face_crop"],
            "all_scores": [80.0],
        },
    }
    consolidated = consolidator.consolidate_tracks(tracks)
    assert 3 in consolidated
    assert len(consolidated) == 3


def test_overlapping_tracks_with_identical_face_never_merged():
    frame1, face1 = _load_real_face("4268fa87", "track_876_full.jpg")
    if frame1 is None:
        pytest.skip("Sample face frame not found on disk")

    consolidator = IdentityConsolidator(face_sim_threshold=0.363)
    tracks = {
        1: {
            "track_id": 1,
            "first_seen_frame": 0,
            "last_seen_frame": 50,
            "first_seen_time": 0.0,
            "last_seen_time": 5.0,
            "total_detections": 20,
            "best_score": 85.0,
            "best_has_real_face": True,
            "best_frame_idx": 25,
            "best_timestamp": 2.5,
            "best_person_bbox": [235, 100, 425, 470],
            "best_face_bbox": face1["bbox"],
            "best_raw_yunet": face1["raw_yunet"],
            "best_quality": {"overall_score": 85.0},
            "best_full_frame": frame1,
            "best_face_crop": face1["face_crop"],
            "all_scores": [85.0],
        },
        2: {
            "track_id": 2,
            "first_seen_frame": 30,
            "last_seen_frame": 80,
            "first_seen_time": 3.0,  # overlaps 3.0..5.0
            "last_seen_time": 8.0,
            "total_detections": 20,
            "best_score": 84.0,
            "best_has_real_face": True,
            "best_frame_idx": 55,
            "best_timestamp": 5.5,
            "best_person_bbox": [235, 100, 425, 470],
            "best_face_bbox": face1["bbox"],
            "best_raw_yunet": face1["raw_yunet"],
            "best_quality": {"overall_score": 84.0},
            "best_full_frame": frame1,
            "best_face_crop": face1["face_crop"],
            "all_scores": [84.0],
        },
    }
    consolidated = consolidator.consolidate_tracks(tracks)
    assert len(consolidated) == 2
