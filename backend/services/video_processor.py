import os
import time
import json
from datetime import datetime, timezone
import cv2
import numpy as np
from typing import Dict, Any, Callable, Optional, List
from services.person_detector import PersonDetector
from services.face_detector import FaceDetector
from services.face_quality import FaceQualityAssessor
from services.best_frame import BestFrameSelector
from services.event_detector import EventDetector
from services.model_registry import load_and_verify_sface


def _bbox_iou(box_a: List[int], box_b: List[int]) -> float:
    ax1, ay1, ax2, ay2 = box_a
    bx1, by1, bx2, by2 = box_b
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    inter = max(0, ix2 - ix1) * max(0, iy2 - iy1)
    if inter <= 0:
        return 0.0
    area_a = max(1, (ax2 - ax1) * (ay2 - ay1))
    area_b = max(1, (bx2 - bx1) * (by2 - by1))
    return inter / float(area_a + area_b - inter)


class VideoProcessor:
    """
    Video processing pipeline for multi-object tracking, full-frame + person-crop
    face detection, biometric evidence extraction, and cryptographic manifest generation.
    """

    def __init__(
        self,
        confidence_threshold: float = 0.35,
        sample_fps: float = 8.0,
        person_model_name: str = "yolo11s.pt",
        face_score_threshold: float = 0.55,
    ):
        self.confidence_threshold = confidence_threshold
        self.sample_fps = max(0.5, float(sample_fps))
        self.person_model_name = person_model_name
        self.face_score_threshold = face_score_threshold

        # Validate required models eagerly so missing/corrupt models fail loudly
        self.person_detector = PersonDetector(
            model_name=self.person_model_name,
            confidence_threshold=self.confidence_threshold,
        )
        self.face_detector = FaceDetector(score_threshold=self.face_score_threshold)
        self.quality_assessor = FaceQualityAssessor()
        _, self.sface_model_info = load_and_verify_sface()

    def process_video(
        self,
        video_path: str,
        output_dir: str,
        task_id: str,
        progress_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
        sample_fps: Optional[float] = None,
    ) -> Dict[str, Any]:
        if not os.path.exists(video_path):
            raise FileNotFoundError(f"Video file not found at: {video_path}")

        os.makedirs(output_dir, exist_ok=True)
        cap = cv2.VideoCapture(video_path)
        if not cap.isOpened():
            raise ValueError(f"Could not open video file: {video_path}")

        effective_sample_fps = max(0.5, float(sample_fps if sample_fps is not None else self.sample_fps))

        raw_total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        raw_fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        fps = raw_fps if (np.isfinite(raw_fps) and 1.0 <= raw_fps <= 120.0) else 25.0
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)

        known_total_frames = raw_total_frames > 0
        estimated_duration = round(raw_total_frames / fps, 2) if (known_total_frames and fps > 0) else 0.0

        # Time-based sampling interval (default 8-10 samples/sec regardless of total frame count)
        sample_interval_sec = 1.0 / effective_sample_fps
        frame_stride = max(1, int(round(fps / effective_sample_fps)))

        # Create a dedicated, freshly reset PersonDetector per job so concurrent runs never share ByteTrack state
        job_person_detector = PersonDetector(
            model_name=self.person_model_name,
            confidence_threshold=self.confidence_threshold,
        )
        job_person_detector.reset_tracker()
        job_face_detector = FaceDetector(score_threshold=self.face_score_threshold)

        selector = BestFrameSelector(output_dir=output_dir)
        event_detector = EventDetector()
        detected_events: List[Dict[str, Any]] = []

        # Standalone face tracker for close-up faces when YOLO misses the person body
        standalone_face_tracks: Dict[int, Dict[str, Any]] = {}
        next_standalone_id = 10001

        start_time = time.time()
        frame_idx = 0
        decoded_frames_count = 0
        processed_frames_count = 0
        total_detections_count = 0
        last_timestamp_sec = 0.0
        next_sample_time_sec = 0.0

        if progress_callback:
            progress_callback({
                "task_id": task_id,
                "status": "processing",
                "progress": 2.0,
                "current_frame": 0,
                "total_frames": raw_total_frames if known_total_frames else 0,
                "processing_fps": 0.0,
                "tracks_count": 0,
            })

        try:
            while True:
                if known_total_frames and (frame_idx % frame_stride != 0):
                    ret = cap.grab()
                    if not ret:
                        break
                    frame_idx += 1
                    continue

                ret, frame = cap.read()
                if not ret or frame is None or frame.size == 0:
                    break

                decoded_frames_count += 1
                if width <= 0 or height <= 0:
                    height, width = frame.shape[:2]

                pos_msec = float(cap.get(cv2.CAP_PROP_POS_MSEC) or 0.0)
                if pos_msec > 0.0:
                    timestamp_sec = round(pos_msec / 1000.0, 2)
                else:
                    timestamp_sec = round(frame_idx / fps, 2)
                last_timestamp_sec = max(last_timestamp_sec, timestamp_sec)

                # For unknown-frame-count streams, gate decoding by timestamp
                if not known_total_frames and timestamp_sec + 1e-6 < next_sample_time_sec:
                    frame_idx += 1
                    continue
                next_sample_time_sec = timestamp_sec + sample_interval_sec

                # 1. Detect and track persons (propagates errors loudly)
                detections = job_person_detector.track(frame, persist=True)
                total_detections_count += len(detections)

                # 2. Run YuNet on full frame (catches close-up faces when YOLO misses)
                full_frame_faces = job_face_detector.detect_faces(frame)
                people_with_faces, full_frame_faces = FaceDetector.associate_faces_with_people(
                    detections, full_frame_faces
                )

                # 2b. Evaluate spatial surveillance events
                if detections:
                    frame_events = event_detector.process_frame_tracks(
                        frame_idx=frame_idx,
                        timestamp_sec=timestamp_sec,
                        detections=detections,
                        zones=[],
                        frame_w=width,
                        frame_h=height,
                    )
                    if frame_events:
                        detected_events.extend(frame_events)

                # 3. Extract verified biometric evidence for each tracked person
                for det in people_with_faces:
                    track_id = det["track_id"]
                    person_bbox = det["bbox"]

                    face_info = det.get("face_info")
                    if face_info is None:
                        # Retry inside upscaled person upper-body box (+ CLAHE for dark/IR)
                        face_info = job_face_detector.detect_face_in_person(frame, person_bbox)

                    if face_info is not None and face_info.get("has_real_face"):
                        quality = self.quality_assessor.assess_crop(
                            face_info["face_crop"],
                            has_real_face=True,
                            face_confidence=face_info.get("confidence"),
                            landmarks=face_info.get("landmarks"),
                            face_bbox=face_info.get("bbox"),
                            crop_bbox=face_info.get("crop_bbox"),
                            frame_shape=(height, width),
                        )
                    else:
                        # Never invent a guessed head crop as a face
                        face_info = None
                        quality = self.quality_assessor.assess_crop(None, has_real_face=False)

                    selector.update_track(
                        track_id=track_id,
                        frame_idx=frame_idx,
                        timestamp_sec=timestamp_sec,
                        full_frame=frame,
                        person_bbox=person_bbox,
                        face_info=face_info,
                        quality_metrics=quality,
                    )

                # 4. Keep standalone close-up full-frame faces missed by YOLO
                for u_face in full_frame_faces:
                    if u_face.get("matched_track_id") is not None:
                        continue
                    fb = u_face["bbox"]
                    matched_sid = None
                    best_iou = 0.0
                    for sid, sdata in standalone_face_tracks.items():
                        if timestamp_sec - sdata["last_time"] <= 2.0:
                            iou = _bbox_iou(fb, sdata["bbox"])
                            if iou > 0.25 and iou > best_iou:
                                best_iou = iou
                                matched_sid = sid
                    if matched_sid is None:
                        matched_sid = next_standalone_id
                        next_standalone_id += 1
                    standalone_face_tracks[matched_sid] = {"bbox": fb, "last_time": timestamp_sec}

                    quality = self.quality_assessor.assess_crop(
                        u_face["face_crop"],
                        has_real_face=True,
                        face_confidence=u_face.get("confidence"),
                        landmarks=u_face.get("landmarks"),
                        face_bbox=u_face.get("bbox"),
                        crop_bbox=u_face.get("crop_bbox"),
                        frame_shape=(height, width),
                    )
                    selector.update_track(
                        track_id=matched_sid,
                        frame_idx=frame_idx,
                        timestamp_sec=timestamp_sec,
                        full_frame=frame,
                        person_bbox=fb,
                        face_info=u_face,
                        quality_metrics=quality,
                    )

                processed_frames_count += 1
                frame_idx += 1

                if progress_callback and (
                    processed_frames_count % 2 == 0
                    or (known_total_frames and frame_idx >= raw_total_frames - frame_stride)
                ):
                    if known_total_frames:
                        pct = min(99.0, max(2.0, round((frame_idx / max(1, raw_total_frames)) * 100, 1)))
                    else:
                        pct = min(95.0, max(5.0, float(processed_frames_count)))
                    elapsed = time.time() - start_time
                    curr_fps = round(frame_idx / max(0.001, elapsed), 1)
                    progress_callback({
                        "task_id": task_id,
                        "status": "processing",
                        "progress": pct,
                        "current_frame": frame_idx,
                        "total_frames": raw_total_frames if known_total_frames else frame_idx,
                        "processing_fps": curr_fps,
                        "tracks_count": len(selector.tracks),
                    })
        finally:
            cap.release()
            job_person_detector.reset_tracker()

        if decoded_frames_count == 0 or width <= 0 or height <= 0:
            raise ValueError(
                f"Video file contains no valid decodable frames (decoded={decoded_frames_count}, dimensions={width}x{height})"
            )

        total_frames = raw_total_frames if known_total_frames else frame_idx
        duration = estimated_duration if estimated_duration > 0 else round(last_timestamp_sec, 2)

        if progress_callback:
            progress_callback({
                "task_id": task_id,
                "status": "processing",
                "progress": 99.2,
                "current_frame": total_frames,
                "total_frames": total_frames,
                "processing_fps": 0.0,
                "tracks_count": len(selector.tracks),
            })

        relative_url_prefix = f"/results/{task_id}"
        tracks_summary = selector.finalize(relative_url_prefix=relative_url_prefix)

        if progress_callback:
            progress_callback({
                "task_id": task_id,
                "status": "processing",
                "progress": 99.7,
                "current_frame": total_frames,
                "total_frames": total_frames,
                "processing_fps": 0.0,
                "tracks_count": len(tracks_summary),
            })

        elapsed_total = round(time.time() - start_time, 2)
        avg_quality = (
            round(sum(t["best_score"] for t in tracks_summary) / len(tracks_summary), 1)
            if tracks_summary else 0.0
        )
        high_quality_count = sum(1 for t in tracks_summary if t["best_score"] >= 65.0)

        video_hash = selector._compute_sha256(video_path)
        video_size = os.path.getsize(video_path) if os.path.exists(video_path) else 0

        evidence_files_list = []
        for t in tracks_summary:
            for tf in t.get("top_faces", []):
                if tf.get("face_sha256") and tf.get("face_image_url"):
                    evidence_files_list.append({
                        "filename": os.path.basename(tf["face_image_url"]),
                        "url": tf["face_image_url"],
                        "sha256": tf["face_sha256"],
                    })
            if t.get("clean_full_frame_sha256"):
                evidence_files_list.append({
                    "filename": f"track_{t['track_id']}_full_clean.jpg",
                    "url": t.get("clean_full_frame_url"),
                    "sha256": t.get("clean_full_frame_sha256"),
                })
            if t.get("full_frame_sha256"):
                evidence_files_list.append({
                    "filename": f"track_{t['track_id']}_full.jpg",
                    "url": t.get("full_frame_url"),
                    "sha256": t.get("full_frame_sha256"),
                })

        loaded_models = {
            "person_detector": getattr(job_person_detector, "model_info", {"loaded": False}),
            "face_detector": getattr(job_face_detector, "model_info", {"loaded": False}),
            "face_recognizer": self.sface_model_info or {"loaded": False},
        }

        integrity_manifest = {
            "original_video": {
                "file_path": video_path,
                "size_bytes": video_size,
                "sha256": video_hash,
            },
            "evidence_files": evidence_files_list,
            "processed_timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "models_used": loaded_models,
            "disclaimer": "SHA-256 cryptographic hashes detect subsequent modification or corruption but do not independently establish source authenticity or chain-of-custody.",
        }

        result_payload = {
            "task_id": task_id,
            "status": "completed",
            "progress": 100.0,
            "models_loaded": loaded_models,
            "metadata": {
                "total_frames": total_frames,
                "fps": round(fps, 2),
                "sample_fps": effective_sample_fps,
                "resolution": f"{width}x{height}",
                "duration_seconds": duration,
                "frames_processed": processed_frames_count,
                "elapsed_time_sec": elapsed_total,
            },
            "summary": {
                "unique_persons_tracked": len(tracks_summary),
                "total_detections": total_detections_count,
                "average_best_quality": avg_quality,
                "high_quality_evidence_count": high_quality_count,
                "events_count": len(detected_events),
            },
            "tracks": tracks_summary,
            "events": detected_events,
            "integrity": integrity_manifest,
        }

        results_json_path = os.path.join(output_dir, "results.json")
        with open(results_json_path, "w", encoding="utf-8") as f:
            json.dump(result_payload, f, indent=2)

        if progress_callback:
            progress_callback({
                "task_id": task_id,
                "status": "completed",
                "progress": 100.0,
                "result": result_payload,
            })

        return result_payload
