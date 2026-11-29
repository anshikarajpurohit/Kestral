import os
from pathlib import Path
from typing import List, Dict, Any, Optional
import numpy as np
from ultralytics import YOLO
from ultralytics.trackers.basetrack import BaseTrack
from services.model_registry import is_git_lfs_pointer


class PersonDetector:
    """
    Person detection and multi-object tracking service utilizing YOLO + ByteTrack.
    Maintains an isolated per-instance track ID space and propagates detection errors loudly.
    """

    def __init__(self, model_name: str = "yolo11s.pt", confidence_threshold: float = 0.35):
        self.confidence_threshold = confidence_threshold
        self._fallback_counter = 1
        self._track_id_map: Dict[int, int] = {}
        self._next_local_id = 1

        backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        local_weight = os.path.join(backend_dir, model_name)
        target_model = local_weight if os.path.exists(local_weight) else model_name

        custom_tracker = os.path.join(backend_dir, "config", "custom_bytetrack.yaml")
        self.tracker_cfg = custom_tracker if os.path.exists(custom_tracker) else "bytetrack.yaml"

        target_path = Path(target_model)
        if not target_path.exists():
            raise RuntimeError(f"Required YOLO weight file not found at {target_path}")
        if is_git_lfs_pointer(target_path):
            raise RuntimeError(f"YOLO weight file at {target_path} is a Git LFS pointer, not a valid binary.")

        try:
            self.model = YOLO(str(target_path))
        except Exception as e:
            raise RuntimeError(f"Failed to load YOLO person detector at {target_path}: {e}") from e

        self.model_info = {
            "name": f"Ultralytics {target_path.stem}",
            "filename": target_path.name,
            "path": str(target_path),
            "size_bytes": target_path.stat().st_size,
            "loaded": True,
        }

    def _map_track_id(self, raw_tid: Optional[int]) -> int:
        if raw_tid is None:
            tid = self._fallback_counter
            self._fallback_counter += 1
            return tid
        raw_int = int(raw_tid)
        if raw_int not in self._track_id_map:
            self._track_id_map[raw_int] = self._next_local_id
            self._next_local_id += 1
        return self._track_id_map[raw_int]

    def track(self, frame: np.ndarray, persist: bool = True) -> List[Dict[str, Any]]:
        """
        Processes a single frame, tracks detected persons, and returns bounding boxes with tracking IDs.
        Propagates tracking/inference exceptions rather than swallowing them.
        """
        if frame is None or frame.size == 0:
            return []

        results = self.model.track(
            source=frame,
            persist=persist,
            tracker=self.tracker_cfg,
            classes=[0],
            conf=self.confidence_threshold,
            imgsz=480,
            verbose=False,
        )

        if not results or len(results) == 0:
            return []

        result = results[0]
        boxes = result.boxes
        if boxes is None or len(boxes) == 0:
            return []

        xyxy = boxes.xyxy.cpu().numpy()
        confidences = boxes.conf.cpu().numpy()
        track_ids = (
            boxes.id.int().cpu().numpy()
            if boxes.id is not None
            else [None] * len(xyxy)
        )

        h, w = frame.shape[:2]
        detections: List[Dict[str, Any]] = []

        for i in range(len(xyxy)):
            x1, y1, x2, y2 = xyxy[i]
            x1 = int(max(0, min(w - 1, x1)))
            y1 = int(max(0, min(h - 1, y1)))
            x2 = int(max(0, min(w, x2)))
            y2 = int(max(0, min(h, y2)))

            if x2 <= x1 or y2 <= y1:
                continue

            conf = float(confidences[i])
            tid = self._map_track_id(track_ids[i])

            detections.append({
                "track_id": tid,
                "bbox": [x1, y1, x2, y2],
                "confidence": round(conf, 3),
                "class_name": "person",
                "width": x2 - x1,
                "height": y2 - y1,
            })

        return detections

    def reset_tracker(self):
        """
        Clears temporal tracking state, resets ByteTrack trackers, and resets ID counters.
        """
        self._fallback_counter = 1
        self._track_id_map.clear()
        self._next_local_id = 1
        BaseTrack.reset_id()
        if hasattr(self.model, "predictor") and self.model.predictor is not None:
            if hasattr(self.model.predictor, "trackers"):
                for tracker in self.model.predictor.trackers:
                    if hasattr(tracker, "reset"):
                        tracker.reset()
                self.model.predictor.trackers = []
