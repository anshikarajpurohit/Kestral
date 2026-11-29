import os
import cv2
import numpy as np
import pytest

from services.face_detector import FaceDetector
from services.face_quality import FaceQualityAssessor


BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_noise_and_blank_and_tiny_crops_score_near_zero():
    rng = np.random.default_rng(42)
    noise = rng.integers(0, 256, size=(128, 128, 3), dtype=np.uint8)
    noise_res = FaceQualityAssessor.assess_crop(noise, has_real_face=True)
    assert noise_res["rejected"] is True
    assert noise_res["overall_score"] <= 5.0
    assert "noise" in noise_res["reason"].lower()

    blank = np.full((128, 128, 3), 120, dtype=np.uint8)
    blank_res = FaceQualityAssessor.assess_crop(blank, has_real_face=True)
    assert blank_res["rejected"] is True
    assert blank_res["overall_score"] == 0.0

    tiny = np.full((16, 16, 3), 140, dtype=np.uint8)
    tiny_res = FaceQualityAssessor.assess_crop(tiny, has_real_face=True)
    assert tiny_res["rejected"] is True
    assert tiny_res["overall_score"] == 0.0


def test_sharp_face_scores_above_blurred_face():
    sample_face = os.path.join(BACKEND_DIR, "results", "4268fa87", "track_876_face.jpg")
    if os.path.exists(sample_face):
        sharp = cv2.imread(sample_face)
    else:
        # Fallback structured face-like pattern
        sharp = np.full((128, 128, 3), 150, dtype=np.uint8)
        cv2.circle(sharp, (42, 48), 8, (30, 30, 30), -1)
        cv2.circle(sharp, (86, 48), 8, (30, 30, 30), -1)
        cv2.line(sharp, (64, 52), (64, 78), (60, 60, 60), 3)
        cv2.line(sharp, (46, 94), (82, 94), (40, 40, 40), 3)

    blurred = cv2.GaussianBlur(sharp, (15, 15), 5.0)
    res_sharp = FaceQualityAssessor.assess_crop(sharp, has_real_face=True, face_confidence=0.9)
    res_blur = FaceQualityAssessor.assess_crop(blurred, has_real_face=True, face_confidence=0.9)

    assert res_sharp["overall_score"] > res_blur["overall_score"]
    assert res_sharp["sub_scores"]["sharpness"] > res_blur["sub_scores"]["sharpness"]
    assert res_sharp["accessories"] == {"mask": "not assessed", "helmet": "not assessed", "cap": "not assessed"}
    assert isinstance(res_sharp["reason"], str) and len(res_sharp["reason"]) > 10


def test_partial_face_and_covered_lower_face_flags():
    # Simulated upper-face detail with flat uniform lower half
    img = np.full((128, 128, 3), 140, dtype=np.uint8)
    cv2.circle(img, (40, 36), 8, (20, 20, 20), -1)
    cv2.circle(img, (88, 36), 8, (20, 20, 20), -1)
    cv2.rectangle(img, (24, 18), (104, 48), (60, 60, 60), 2)
    # Lower half stays completely flat (covered)
    res = FaceQualityAssessor.assess_crop(
        img,
        has_real_face=True,
        face_confidence=0.8,
        face_bbox=[0, 10, 100, 110],
        frame_shape=(480, 640),
    )
    assert res["flags"]["partial_face"] is True
    assert res["flags"]["likely_covered_lower_face"] is True


def test_pose_penalty_for_extreme_yaw():
    img = np.full((128, 128, 3), 70, dtype=np.uint8)
    cv2.ellipse(img, (64, 64), (44, 52), 0, 0, 360, (185, 165, 150), -1)
    cv2.circle(img, (44, 48), 8, (30, 30, 30), -1)
    cv2.circle(img, (84, 48), 8, (30, 30, 30), -1)
    cv2.line(img, (64, 54), (64, 76), (80, 65, 60), 4)
    cv2.line(img, (46, 92), (82, 92), (40, 40, 40), 4)

    frontal_lm = [[44, 48], [84, 48], [64, 70], [48, 92], [80, 92]]
    yawed_lm = [[44, 48], [84, 48], [82, 70], [56, 92], [86, 92]]

    res_frontal = FaceQualityAssessor.assess_crop(img, has_real_face=True, landmarks=frontal_lm)
    res_yawed = FaceQualityAssessor.assess_crop(img, has_real_face=True, landmarks=yawed_lm)
    assert res_frontal["rejected"] is False
    assert res_frontal["sub_scores"]["pose"] > res_yawed["sub_scores"]["pose"]
