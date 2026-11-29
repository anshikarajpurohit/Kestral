"""
Kestral AI — Forensic Face Quality Assessor.

Scores ONLY verified faces (returns 0.0 / rejected when has_real_face=False).
Rejects unstructured noise, blank/flat images, and tiny crops.
Computes denoised fixed-crop sharpness, pixel face size, exposure, 5-landmark
pose, detector confidence, and occlusion/partial-face flags with plain-English reasons.
"""

from typing import Any, Dict, List, Optional, Tuple
import cv2
import numpy as np


class FaceQualityAssessor:
    """Evaluates biometric and photographic quality on verified face crops."""

    FIXED_CROP_SIZE = 128
    MIN_SIDE_PX = 24
    MIN_AREA_PX = 24 * 24

    @staticmethod
    def _empty_result(
        reason: str,
        has_real_face: bool = False,
        grade: str = "REJECTED",
        w: int = 0,
        h: int = 0,
        partial_face: bool = False,
        covered_lower_face: bool = False,
    ) -> Dict[str, Any]:
        return {
            "overall_score": 0.0,
            "grade": grade,
            "rejected": True,
            "reason": reason,
            "has_real_face": has_real_face,
            "sub_scores": {
                "sharpness": 0.0,
                "face_size": 0.0,
                "exposure": 0.0,
                "pose": 0.0,
                "detector_confidence": 0.0,
                "occlusion": 0.0,
            },
            "flags": {
                "partial_face": partial_face,
                "likely_covered_lower_face": covered_lower_face,
            },
            "accessories": {
                "mask": "not assessed",
                "helmet": "not assessed",
                "cap": "not assessed",
            },
            # Legacy flat keys for downstream compatibility
            "sharpness": 0.0,
            "sharpness_normalized": 0.0,
            "resolution_score": 0.0,
            "brightness": 0.0,
            "brightness_score": 0.0,
            "contrast": 0.0,
            "contrast_score": 0.0,
            "pose_score": 0.0,
            "confidence_score": 0.0,
            "occlusion_score": 0.0,
            "crop_width": w,
            "crop_height": h,
            "face_size_px": w * h,
        }

    @staticmethod
    def _compute_pose_from_landmarks(
        landmarks: Optional[List[List[int]]],
    ) -> Tuple[float, Dict[str, Any]]:
        """Estimates roll and yaw symmetry from YuNet 5-point landmarks."""
        if not landmarks or len(landmarks) < 5:
            return 70.0, {"roll_deg": None, "yaw_offset": None, "assessed": False}

        re = np.array(landmarks[0], dtype=np.float32)
        le = np.array(landmarks[1], dtype=np.float32)
        nose = np.array(landmarks[2], dtype=np.float32)
        rm = np.array(landmarks[3], dtype=np.float32)
        lm = np.array(landmarks[4], dtype=np.float32)

        eye_vec = le - re
        eye_dist = float(np.linalg.norm(eye_vec))
        if eye_dist < 4.0:
            return 25.0, {"roll_deg": None, "yaw_offset": None, "assessed": True}

        roll_deg = abs(float(np.degrees(np.arctan2(eye_vec[1], max(1e-3, abs(eye_vec[0]))))))
        eye_mid_x = 0.5 * (re[0] + le[0])
        mouth_mid_x = 0.5 * (rm[0] + lm[0])
        yaw_nose_offset = abs(float(nose[0]) - float(eye_mid_x)) / eye_dist
        yaw_mouth_offset = abs(float(mouth_mid_x) - float(eye_mid_x)) / eye_dist
        yaw_offset = max(yaw_nose_offset, yaw_mouth_offset * 0.85)

        roll_score = max(0.0, 100.0 - max(0.0, roll_deg - 4.0) * 3.0)
        yaw_score = max(0.0, 100.0 - max(0.0, yaw_offset - 0.08) * 180.0)
        pose_score = round(0.45 * roll_score + 0.55 * yaw_score, 1)
        return pose_score, {
            "roll_deg": round(roll_deg, 1),
            "yaw_offset": round(yaw_offset, 3),
            "assessed": True,
        }

    @classmethod
    def assess_crop(
        cls,
        crop_img: Optional[np.ndarray],
        has_real_face: bool = True,
        face_confidence: Optional[float] = None,
        landmarks: Optional[List[List[int]]] = None,
        face_bbox: Optional[List[int]] = None,
        crop_bbox: Optional[List[int]] = None,
        frame_shape: Optional[Tuple[int, int]] = None,
    ) -> Dict[str, Any]:
        """
        Evaluates a verified face crop and returns overall score, sub-scores,
        occlusion/partial flags, accessory assessment status, and plain-English reason.
        """
        if not has_real_face:
            return cls._empty_result(
                reason="Person only, no face detected.",
                has_real_face=False,
                grade="N/A",
            )

        if crop_img is None or crop_img.size == 0:
            return cls._empty_result(reason="Rejected: empty face crop.", has_real_face=True)

        h, w = crop_img.shape[:2]
        if min(h, w) < cls.MIN_SIDE_PX or (h * w) < cls.MIN_AREA_PX:
            return cls._empty_result(
                reason=f"Rejected: tiny face crop ({w}x{h}px < {cls.MIN_SIDE_PX}px minimum).",
                has_real_face=True,
                w=w,
                h=h,
            )

        gray = cv2.cvtColor(crop_img, cv2.COLOR_BGR2GRAY) if crop_img.ndim == 3 else crop_img
        mean_luma = float(np.mean(gray))
        std_luma = float(np.std(gray))
        p5, p95 = np.percentile(gray, [5, 95])
        dyn_range = float(p95 - p5)

        if std_luma < 6.0 or dyn_range < 12.0:
            return cls._empty_result(
                reason=f"Rejected: blank or uniform crop (std={std_luma:.1f}, range={dyn_range:.1f}).",
                has_real_face=True,
                w=w,
                h=h,
            )

        # Fixed-size grayscale crop for consistent sharpness & noise analysis
        fixed = cv2.resize(
            gray,
            (cls.FIXED_CROP_SIZE, cls.FIXED_CROP_SIZE),
            interpolation=cv2.INTER_AREA if min(w, h) > cls.FIXED_CROP_SIZE else cv2.INTER_CUBIC,
        )

        # Light denoising before measuring sharpness
        denoised = cv2.GaussianBlur(fixed, (3, 3), 0.8)
        low_freq = cv2.GaussianBlur(fixed, (7, 7), 1.8)
        low_freq_std = float(np.std(low_freq))
        fixed_std = max(1e-6, float(np.std(fixed)))
        structure_retention = low_freq_std / fixed_std

        lap_raw = float(cv2.Laplacian(fixed, cv2.CV_64F).var())
        lap_denoised = float(cv2.Laplacian(denoised, cv2.CV_64F).var())
        lap_retention = lap_denoised / max(1e-6, lap_raw)

        # Random white noise collapses under Gaussian smoothing (low structure retention + low lap retention)
        if structure_retention < 0.35 and lap_retention < 0.25:
            return cls._empty_result(
                reason=(
                    f"Rejected: unstructured random noise "
                    f"(structure_retention={structure_retention:.2f}, lap_retention={lap_retention:.2f})."
                ),
                has_real_face=True,
                w=w,
                h=h,
            )

        # 1. Sharpness sub-score (after light denoising on fixed 128x128 crop)
        sharpness_score = round(min(100.0, (lap_denoised / 280.0) ** 0.65 * 100.0), 1)
        if structure_retention < 0.45:
            sharpness_score = round(sharpness_score * 0.4, 1)

        # 2. Face size in pixels sub-score
        if face_bbox and len(face_bbox) == 4:
            fw = max(1, int(face_bbox[2] - face_bbox[0]))
            fh = max(1, int(face_bbox[3] - face_bbox[1]))
        else:
            fw, fh = w, h
        face_area = fw * fh
        size_score = round(min(100.0, (face_area / 12000.0) ** 0.5 * 100.0), 1)

        # 3. Exposure & contrast sub-score
        clipped_ratio = float(np.mean((gray < 12) | (gray > 243)))
        if mean_luma < 40.0:
            bright_score = max(10.0, (mean_luma / 40.0) * 50.0)
        elif mean_luma > 220.0:
            bright_score = max(10.0, ((255.0 - mean_luma) / 35.0) * 55.0)
        else:
            bright_score = max(25.0, 100.0 - (abs(mean_luma - 128.0) / 92.0) * 45.0)
        contrast_norm = min(100.0, (std_luma / 52.0) * 100.0)
        exposure_score = round(
            max(0.0, (0.55 * bright_score + 0.45 * contrast_norm) * (1.0 - 0.6 * clipped_ratio)),
            1,
        )

        # 4. Pose sub-score from 5 landmarks
        pose_score, pose_meta = cls._compute_pose_from_landmarks(landmarks)

        # 5. Detector confidence sub-score
        if face_confidence is not None:
            conf_score = round(float(np.clip(float(face_confidence) * 100.0, 0.0, 100.0)), 1)
        else:
            conf_score = 75.0

        # 6. Occlusion & partial-face checks
        partial_face = False
        if frame_shape and face_bbox and len(face_bbox) == 4:
            fh_img, fw_img = frame_shape[:2]
            if (
                face_bbox[0] <= 2
                or face_bbox[1] <= 2
                or face_bbox[2] >= fw_img - 2
                or face_bbox[3] >= fh_img - 2
            ):
                partial_face = True

        # Check upper-face (eyes) vs lower-face (nose-mouth-chin) gradient energy for likely lower occlusion
        upper_half = fixed[: cls.FIXED_CROP_SIZE // 2, :]
        lower_half = fixed[cls.FIXED_CROP_SIZE // 2 :, :]
        upper_grad = float(np.std(cv2.Sobel(upper_half, cv2.CV_32F, 1, 1, ksize=3)))
        lower_grad = float(np.std(cv2.Sobel(lower_half, cv2.CV_32F, 1, 1, ksize=3)))
        lower_uniform = float(np.std(lower_half))

        likely_covered_lower_face = False
        if upper_grad > 12.0 and (lower_grad / max(1e-3, upper_grad) < 0.35 or lower_uniform < 10.0):
            likely_covered_lower_face = True

        if landmarks and len(landmarks) >= 5 and crop_bbox and len(crop_bbox) == 4:
            # Check if any landmark sits outside crop or tightly clipped on border
            cx1, cy1, cx2, cy2 = crop_bbox
            for lx, ly in landmarks:
                if lx <= cx1 + 1 or lx >= cx2 - 1 or ly <= cy1 + 1 or ly >= cy2 - 1:
                    partial_face = True
                    break

        occlusion_score = 100.0
        if partial_face:
            occlusion_score -= 35.0
        if likely_covered_lower_face:
            occlusion_score -= 35.0
        occlusion_score = round(max(10.0, occlusion_score), 1)

        composite = (
            sharpness_score * 0.28
            + size_score * 0.18
            + exposure_score * 0.16
            + pose_score * 0.14
            + conf_score * 0.14
            + occlusion_score * 0.10
        )
        final_score = round(float(np.clip(composite, 0.0, 100.0)), 1)

        if final_score >= 78.0:
            grade = "A"
        elif final_score >= 62.0:
            grade = "B"
        elif final_score >= 45.0:
            grade = "C"
        else:
            grade = "D"

        issues: List[str] = []
        if sharpness_score < 45.0:
            issues.append("motion blur or low sharpness")
        if size_score < 45.0:
            issues.append(f"small face ({fw}x{fh}px)")
        if exposure_score < 45.0:
            issues.append("poor exposure/contrast")
        if pose_meta.get("assessed") and pose_score < 60.0:
            issues.append("angled head pose")
        if partial_face:
            issues.append("partial face near frame border")
        if likely_covered_lower_face:
            issues.append("likely covered lower face")

        if issues:
            reason = f"Scored {final_score}/100 ({fw}x{fh}px): " + ", ".join(issues) + "."
        else:
            reason = f"Clear verified face ({fw}x{fh}px, sharp, well-exposed, frontal pose)."

        return {
            "overall_score": final_score,
            "grade": grade,
            "rejected": False,
            "reason": reason,
            "has_real_face": True,
            "sub_scores": {
                "sharpness": sharpness_score,
                "face_size": size_score,
                "exposure": exposure_score,
                "pose": pose_score,
                "detector_confidence": conf_score,
                "occlusion": occlusion_score,
            },
            "pose_details": pose_meta,
            "flags": {
                "partial_face": partial_face,
                "likely_covered_lower_face": likely_covered_lower_face,
            },
            # Mask/helmet/cap cannot be claimed without a tested classifier
            "accessories": {
                "mask": "not assessed",
                "helmet": "not assessed",
                "cap": "not assessed",
            },
            # Compatibility fields
            "sharpness": round(lap_denoised, 1),
            "sharpness_normalized": sharpness_score,
            "resolution_score": size_score,
            "brightness": round(mean_luma, 1),
            "brightness_score": round(bright_score, 1),
            "contrast": round(std_luma, 1),
            "contrast_score": round(contrast_norm, 1),
            "pose_score": pose_score,
            "confidence_score": conf_score,
            "occlusion_score": occlusion_score,
            "crop_width": fw,
            "crop_height": fh,
            "face_size_px": face_area,
        }
