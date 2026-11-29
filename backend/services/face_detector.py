from typing import Any, Dict, List, Optional, Tuple
import cv2
import numpy as np
from services.model_registry import load_and_verify_yunet


class FaceDetector:
    """
    Facial detection & 5-point landmark extractor using OpenCV YuNet DNN.

    Supports:
    - Full-frame detection (captures close-ups when person detector misses)
    - Upscaled person upper-body crop detection (captures distant/small faces)
    - Optional CLAHE preprocessing for dark/IR frames (evidence always cropped from original pixels)
    - Strict verified-face output only (never fabricates guessed head crops)
    """

    def __init__(self, score_threshold: float = 0.55, model_path: Optional[str] = None):
        self.score_threshold = score_threshold
        self.yunet, self.model_info = load_and_verify_yunet(
            model_path=model_path,
            score_threshold=self.score_threshold,
            nms_threshold=0.3,
        )

    @staticmethod
    def _apply_clahe_bgr(img: np.ndarray, clip_limit: float = 2.5, grid_size: Tuple[int, int] = (8, 8)) -> np.ndarray:
        """Applies luminance CLAHE for dark/IR detection without altering the original image."""
        lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
        l_chan, a_chan, b_chan = cv2.split(lab)
        clahe = cv2.createCLAHE(clipLimit=clip_limit, tileGridSize=grid_size)
        l_eq = clahe.apply(l_chan)
        merged = cv2.merge([l_eq, a_chan, b_chan])
        return cv2.cvtColor(merged, cv2.COLOR_LAB2BGR)

    @staticmethod
    def _is_dark_or_low_contrast(img: np.ndarray) -> bool:
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        return float(np.mean(gray)) < 90.0 or float(np.std(gray)) < 35.0

    def _run_yunet(self, img: np.ndarray, thresh: float) -> Optional[np.ndarray]:
        h, w = img.shape[:2]
        if w < 16 or h < 16:
            return None
        self.yunet.setInputSize((w, h))
        if hasattr(self.yunet, "setScoreThreshold"):
            self.yunet.setScoreThreshold(thresh)
        _, faces = self.yunet.detect(img)
        return faces

    @staticmethod
    def _parse_yunet_face(
        face_row: np.ndarray,
        scale: float,
        offset_x: int,
        offset_y: int,
        frame_w: int,
        frame_h: int,
        used_clahe: bool,
    ) -> Optional[Dict[str, Any]]:
        conf = float(face_row[-1])
        inv_scale = 1.0 / scale

        fx = float(face_row[0]) * inv_scale
        fy = float(face_row[1]) * inv_scale
        fw = float(face_row[2]) * inv_scale
        fh = float(face_row[3]) * inv_scale

        raw_x1 = int(max(0, min(frame_w - 1, round(offset_x + fx))))
        raw_y1 = int(max(0, min(frame_h - 1, round(offset_y + fy))))
        raw_x2 = int(max(0, min(frame_w, round(offset_x + fx + fw))))
        raw_y2 = int(max(0, min(frame_h, round(offset_y + fy + fh))))

        if raw_x2 <= raw_x1 or raw_y2 <= raw_y1:
            return None

        landmarks_raw = face_row[4:14].reshape(5, 2)
        landmarks: List[List[int]] = []
        raw_yunet_row = [
            float(offset_x + fx),
            float(offset_y + fy),
            float(fw),
            float(fh),
        ]
        for pt in landmarks_raw:
            lx_f = float(offset_x + pt[0] * inv_scale)
            ly_f = float(offset_y + pt[1] * inv_scale)
            raw_yunet_row.extend([lx_f, ly_f])
            lx = int(max(0, min(frame_w - 1, round(lx_f))))
            ly = int(max(0, min(frame_h - 1, round(ly_f))))
            landmarks.append([lx, ly])
        raw_yunet_row.append(conf)

        return {
            "bbox": [raw_x1, raw_y1, raw_x2, raw_y2],
            "width": raw_x2 - raw_x1,
            "height": raw_y2 - raw_y1,
            "confidence": round(conf, 3),
            "landmarks": landmarks,
            "landmarks_named": {
                "right_eye": landmarks[0],
                "left_eye": landmarks[1],
                "nose": landmarks[2],
                "right_mouth": landmarks[3],
                "left_mouth": landmarks[4],
            },
            "raw_yunet": raw_yunet_row,
            "has_real_face": True,
            "used_clahe": used_clahe,
        }

    def detect_face_in_person(
        self, frame: np.ndarray, person_bbox: List[int]
    ) -> Optional[Dict[str, Any]]:
        """
        Locates a verified face within a person's upper body (with upscaling for small faces
        and optional CLAHE for dark/IR frames). Crops evidence strictly from ORIGINAL pixels.
        Returns None when no face is detected (never guesses a head crop).
        """
        if frame is None or frame.size == 0:
            return None

        h, w = frame.shape[:2]
        px1, py1, px2, py2 = person_bbox
        px1, py1 = max(0, px1), max(0, py1)
        px2, py2 = min(w, px2), min(h, py2)

        p_width = px2 - px1
        p_height = py2 - py1

        if p_width < 15 or p_height < 25:
            return None

        head_region_h = int(p_height * 0.60)
        crop_y2 = min(h, py1 + head_region_h)
        upper_crop = frame[py1:crop_y2, px1:px2]

        if upper_crop.size == 0:
            return None

        uh, uw = upper_crop.shape[:2]
        if uw < 16 or uh < 16:
            return None

        max_dim = max(uw, uh)
        if max_dim < 240:
            scale = min(3.0, 240.0 / max_dim)
            net_w = max(16, int(round(uw * scale)))
            net_h = max(16, int(round(uh * scale)))
            input_img = cv2.resize(upper_crop, (net_w, net_h), interpolation=cv2.INTER_CUBIC)
        elif max_dim > 480:
            scale = 480.0 / max_dim
            net_w = max(16, int(round(uw * scale)))
            net_h = max(16, int(round(uh * scale)))
            input_img = cv2.resize(upper_crop, (net_w, net_h), interpolation=cv2.INTER_AREA)
        else:
            scale = 1.0
            net_w, net_h = uw, uh
            input_img = upper_crop

        used_clahe = False
        faces = self._run_yunet(input_img, self.score_threshold)
        valid_faces = [f for f in (faces if faces is not None else []) if float(f[-1]) >= self.score_threshold]

        if not valid_faces and self._is_dark_or_low_contrast(input_img):
            clahe_img = self._apply_clahe_bgr(input_img, clip_limit=2.5, grid_size=(4, 4))
            clahe_faces = self._run_yunet(clahe_img, self.score_threshold)
            valid_faces = [
                f for f in (clahe_faces if clahe_faces is not None else []) if float(f[-1]) >= self.score_threshold
            ]
            if valid_faces:
                used_clahe = True

        if not valid_faces:
            return None

        best_face = max(valid_faces, key=lambda f: float(f[-1]))
        parsed = self._parse_yunet_face(
            best_face,
            scale=scale,
            offset_x=px1,
            offset_y=py1,
            frame_w=w,
            frame_h=h,
            used_clahe=used_clahe,
        )
        if parsed is None:
            return None

        bx1, by1, bx2, by2 = parsed["bbox"]
        fw = bx2 - bx1
        fh = by2 - by1
        pad_x = int(fw * 0.20)
        pad_y = int(fh * 0.25)

        crop_x1 = max(0, bx1 - pad_x)
        crop_y1 = max(0, by1 - pad_y)
        crop_x2 = min(w, bx2 + pad_x)
        crop_y2 = min(h, by2 + pad_y)

        # Evidence crop always taken from ORIGINAL pixels
        face_crop = frame[crop_y1:crop_y2, crop_x1:crop_x2]
        if face_crop.size == 0:
            return None

        parsed["crop_bbox"] = [crop_x1, crop_y1, crop_x2, crop_y2]
        parsed["face_crop"] = face_crop
        return parsed

    def detect_faces(
        self, frame: np.ndarray, score_threshold: Optional[float] = None
    ) -> List[Dict[str, Any]]:
        """
        Detects all faces in the full frame using YuNet (upscaling small frames and
        trying CLAHE on dark/IR frames, while always cropping evidence from original pixels).
        """
        if frame is None or frame.size == 0:
            return []

        h, w = frame.shape[:2]
        thresh = score_threshold if score_threshold is not None else self.score_threshold

        max_dim = max(w, h)
        if max_dim < 320:
            scale = min(3.0, 320.0 / max_dim)
            net_w = max(16, int(round(w * scale)))
            net_h = max(16, int(round(h * scale)))
            input_img = cv2.resize(frame, (net_w, net_h), interpolation=cv2.INTER_CUBIC)
        else:
            scale = 1.0
            net_w, net_h = w, h
            input_img = frame

        used_clahe = False
        faces = self._run_yunet(input_img, thresh)
        valid_faces = [f for f in (faces if faces is not None else []) if float(f[-1]) >= thresh]

        if not valid_faces and self._is_dark_or_low_contrast(input_img):
            clahe_img = self._apply_clahe_bgr(input_img, clip_limit=2.5, grid_size=(8, 8))
            clahe_faces = self._run_yunet(clahe_img, thresh)
            valid_faces = [f for f in (clahe_faces if clahe_faces is not None else []) if float(f[-1]) >= thresh]
            if valid_faces:
                used_clahe = True

        if not valid_faces:
            return []

        results: List[Dict[str, Any]] = []
        for face_row in valid_faces:
            parsed = self._parse_yunet_face(
                face_row,
                scale=scale,
                offset_x=0,
                offset_y=0,
                frame_w=w,
                frame_h=h,
                used_clahe=used_clahe,
            )
            if parsed is None:
                continue

            bx1, by1, bx2, by2 = parsed["bbox"]
            fw = bx2 - bx1
            fh = by2 - by1
            pad_x = int(fw * 0.20)
            pad_y = int(fh * 0.25)
            cx1 = max(0, bx1 - pad_x)
            cy1 = max(0, by1 - pad_y)
            cx2 = min(w, bx2 + pad_x)
            cy2 = min(h, by2 + pad_y)

            face_crop = frame[cy1:cy2, cx1:cx2]
            if face_crop.size == 0:
                continue

            parsed["crop_bbox"] = [cx1, cy1, cx2, cy2]
            parsed["face_crop"] = face_crop
            results.append(parsed)

        return results

    @staticmethod
    def associate_faces_with_people(
        people: List[Dict[str, Any]], faces: List[Dict[str, Any]]
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """
        Spatially associates detected faces with tracked persons.
        Matches a face to a person if the face center or substantial area falls
        within the person bounding box.
        """
        for face in faces:
            face["matched_track_id"] = None

        for person in people:
            px1, py1, px2, py2 = person["bbox"]
            best_face = None
            best_overlap = 0.0

            for face in faces:
                if face.get("matched_track_id") is not None:
                    continue

                fx1, fy1, fx2, fy2 = face["bbox"]
                fcx = (fx1 + fx2) / 2.0
                fcy = (fy1 + fy2) / 2.0

                if px1 <= fcx <= px2 and py1 <= fcy <= py2:
                    ix1 = max(px1, fx1)
                    iy1 = max(py1, fy1)
                    ix2 = min(px2, fx2)
                    iy2 = min(py2, fy2)
                    inter_area = max(0, ix2 - ix1) * max(0, iy2 - iy1)
                    f_area = max(1, (fx2 - fx1) * (fy2 - fy1))
                    overlap = inter_area / f_area

                    if overlap > best_overlap:
                        best_overlap = overlap
                        best_face = face

            if best_face is not None and best_overlap >= 0.30:
                best_face["matched_track_id"] = person["track_id"]
                person["face_bbox"] = best_face["bbox"]
                person["face_confidence"] = best_face["confidence"]
                person["landmarks"] = best_face.get("landmarks", [])
                person["face_info"] = best_face
            else:
                person["face_bbox"] = None
                person["face_confidence"] = None
                person["landmarks"] = []
                person["face_info"] = None

        return people, faces
