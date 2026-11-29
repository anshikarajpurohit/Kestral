import hashlib
import os
from typing import Any, Dict, List, Optional
import cv2
import numpy as np


class BestFrameSelector:
    """
    Manages identity tracks across video sequences and isolates up to the top 3
    time-spaced, highest-quality verified face crops per person, along with both
    clean unannotated and annotated full-frame evidence with SHA-256 hashes.
    """

    def __init__(
        self,
        output_dir: str,
        consolidate_identities: bool = True,
        top_k_faces: int = 3,
        min_time_spacing_sec: float = 1.5,
    ):
        self.output_dir = output_dir
        self.consolidate_identities = consolidate_identities
        self.top_k_faces = max(1, int(top_k_faces))
        self.min_time_spacing_sec = max(0.0, float(min_time_spacing_sec))
        os.makedirs(output_dir, exist_ok=True)
        self.tracks: Dict[int, Dict[str, Any]] = {}

    @staticmethod
    def _prune_candidates(candidates: List[Dict[str, Any]], max_keep: int = 18) -> List[Dict[str, Any]]:
        if len(candidates) <= max_keep:
            return candidates
        # Retain highest-scoring candidates while preserving temporal spread
        by_score = sorted(candidates, key=lambda c: c["score"], reverse=True)
        kept: List[Dict[str, Any]] = []
        for cand in by_score:
            if all(abs(cand["timestamp_sec"] - k["timestamp_sec"]) >= 0.75 for k in kept):
                kept.append(cand)
            if len(kept) >= max_keep:
                break
        if len(kept) < max_keep:
            seen_frames = {k["frame_idx"] for k in kept}
            for cand in by_score:
                if cand["frame_idx"] not in seen_frames:
                    kept.append(cand)
                    seen_frames.add(cand["frame_idx"])
                if len(kept) >= max_keep:
                    break
        return kept

    def update_track(
        self,
        track_id: int,
        frame_idx: int,
        timestamp_sec: float,
        full_frame: np.ndarray,
        person_bbox: List[int],
        face_info: Optional[Dict[str, Any]],
        quality_metrics: Dict[str, Any],
    ):
        score = float(quality_metrics.get("overall_score", 0.0))
        has_real_face = bool(quality_metrics.get("has_real_face", False))

        candidate_entry = None
        if has_real_face and face_info and face_info.get("face_crop") is not None:
            candidate_entry = {
                "frame_idx": int(frame_idx),
                "timestamp_sec": float(timestamp_sec),
                "score": score,
                "person_bbox": list(person_bbox),
                "face_bbox": list(face_info["bbox"]) if face_info.get("bbox") else None,
                "landmarks": face_info.get("landmarks"),
                "raw_yunet": face_info.get("raw_yunet"),
                "face_confidence": face_info.get("confidence"),
                "used_clahe": bool(face_info.get("used_clahe", False)),
                "quality": quality_metrics,
                "face_crop": face_info["face_crop"].copy(),
                "full_frame": full_frame.copy(),
            }

        if track_id not in self.tracks:
            self.tracks[track_id] = {
                "track_id": track_id,
                "first_seen_frame": frame_idx,
                "last_seen_frame": frame_idx,
                "first_seen_time": timestamp_sec,
                "last_seen_time": timestamp_sec,
                "total_detections": 1,
                "best_score": score,
                "best_has_real_face": has_real_face,
                "best_frame_idx": frame_idx,
                "best_timestamp": timestamp_sec,
                "best_person_bbox": person_bbox,
                "best_face_bbox": face_info.get("bbox") if face_info and has_real_face else None,
                "best_landmarks": face_info.get("landmarks") if face_info and has_real_face else None,
                "best_raw_yunet": face_info.get("raw_yunet") if face_info and has_real_face else None,
                "best_face_confidence": face_info.get("confidence") if face_info and has_real_face else None,
                "best_used_clahe": bool(face_info.get("used_clahe", False)) if face_info else False,
                "best_quality": quality_metrics,
                "best_full_frame": full_frame.copy(),
                "best_face_crop": (
                    face_info["face_crop"].copy()
                    if (has_real_face and face_info and face_info.get("face_crop") is not None)
                    else None
                ),
                "all_scores": [score],
                "candidates": [candidate_entry] if candidate_entry is not None else [],
            }
        else:
            t = self.tracks[track_id]
            t["last_seen_frame"] = frame_idx
            t["last_seen_time"] = timestamp_sec
            t["total_detections"] += 1
            t["all_scores"].append(score)

            if candidate_entry is not None:
                t.setdefault("candidates", []).append(candidate_entry)
                t["candidates"] = self._prune_candidates(t["candidates"])

            prev_real = t.get("best_has_real_face", False)
            should_replace = False

            if has_real_face and not prev_real:
                should_replace = True
            elif has_real_face == prev_real:
                if score > t["best_score"] or (has_real_face and t["best_face_crop"] is None):
                    should_replace = True

            if should_replace:
                t["best_score"] = score
                t["best_has_real_face"] = has_real_face
                t["best_frame_idx"] = frame_idx
                t["best_timestamp"] = timestamp_sec
                t["best_person_bbox"] = person_bbox
                t["best_face_bbox"] = face_info.get("bbox") if face_info and has_real_face else None
                t["best_landmarks"] = face_info.get("landmarks") if face_info and has_real_face else None
                t["best_raw_yunet"] = face_info.get("raw_yunet") if face_info and has_real_face else None
                t["best_face_confidence"] = face_info.get("confidence") if face_info and has_real_face else None
                t["best_used_clahe"] = bool(face_info.get("used_clahe", False)) if face_info else False
                t["best_quality"] = quality_metrics
                t["best_full_frame"] = full_frame.copy()
                if has_real_face and face_info and face_info.get("face_crop") is not None:
                    t["best_face_crop"] = face_info["face_crop"].copy()
                elif not has_real_face:
                    t["best_face_crop"] = None

    def _select_top_spaced_faces(self, data: Dict[str, Any]) -> List[Dict[str, Any]]:
        candidates = list(data.get("candidates") or [])
        if not candidates and data.get("best_has_real_face") and data.get("best_face_crop") is not None:
            candidates = [
                {
                    "frame_idx": int(data["best_frame_idx"]),
                    "timestamp_sec": float(data["best_timestamp"]),
                    "score": float(data["best_score"]),
                    "face_crop": data["best_face_crop"],
                    "quality": data.get("best_quality", {}),
                    "face_confidence": data.get("best_face_confidence"),
                }
            ]

        if not candidates:
            return []

        ranked = sorted(candidates, key=lambda c: (c["score"], -c["frame_idx"]), reverse=True)
        selected: List[Dict[str, Any]] = []
        for cand in ranked:
            if all(abs(cand["timestamp_sec"] - s["timestamp_sec"]) >= self.min_time_spacing_sec for s in selected):
                selected.append(cand)
            if len(selected) >= self.top_k_faces:
                break
        return selected

    def finalize(self, relative_url_prefix: str = "") -> List[Dict[str, Any]]:
        if self.consolidate_identities and len(self.tracks) > 1:
            from services.identity_consolidator import IdentityConsolidator

            consolidator = IdentityConsolidator()
            self.tracks = consolidator.consolidate_tracks(self.tracks)

        finalized_tracks: List[Dict[str, Any]] = []

        for track_id, data in self.tracks.items():
            clean_full_filename = f"track_{track_id}_full_clean.jpg"
            annotated_full_filename = f"track_{track_id}_full.jpg"

            clean_full_path = os.path.join(self.output_dir, clean_full_filename)
            annotated_full_path = os.path.join(self.output_dir, annotated_full_filename)

            # 1. Save clean unannotated full frame
            clean_frame = data["best_full_frame"]
            cv2.imwrite(clean_full_path, clean_frame)
            clean_full_sha256 = self._compute_sha256(clean_full_path)

            # 2. Save separate annotated full frame
            annotated_frame = clean_frame.copy()
            px1, py1, px2, py2 = data["best_person_bbox"]
            cv2.rectangle(annotated_frame, (px1, py1), (px2, py2), (16, 185, 129), 2)

            has_face = bool(data.get("best_has_real_face", False))
            status_label = "face detected" if has_face else "person only, no face detected"
            label = f"ID #{track_id} | {status_label}"
            cv2.putText(
                annotated_frame,
                label,
                (px1, max(25, py1 - 8)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.6,
                (16, 185, 129),
                2,
                cv2.LINE_AA,
            )

            if data["best_face_bbox"] and has_face:
                fx1, fy1, fx2, fy2 = data["best_face_bbox"]
                cv2.rectangle(annotated_frame, (fx1, fy1), (fx2, fy2), (6, 182, 212), 2)

            cv2.imwrite(annotated_full_path, annotated_frame)
            full_frame_sha256 = self._compute_sha256(annotated_full_path)

            # 3. Save up to top 3 time-spaced face crops (never invent a head crop when no face)
            top_faces_meta: List[Dict[str, Any]] = []
            face_image_url = None
            face_sha256 = None

            if has_face:
                top_candidates = self._select_top_spaced_faces(data)
                for rank_idx, cand in enumerate(top_candidates, start=1):
                    fname = f"track_{track_id}_face.jpg" if rank_idx == 1 else f"track_{track_id}_face_{rank_idx}.jpg"
                    fpath = os.path.join(self.output_dir, fname)
                    cv2.imwrite(fpath, cand["face_crop"])
                    fhash = self._compute_sha256(fpath)
                    furl = f"{relative_url_prefix}/{fname}".replace("//", "/")
                    if rank_idx == 1:
                        face_image_url = furl
                        face_sha256 = fhash
                    top_faces_meta.append({
                        "rank": rank_idx,
                        "frame_idx": int(cand["frame_idx"]),
                        "timestamp_sec": round(float(cand["timestamp_sec"]), 2),
                        "score": round(float(cand["score"]), 1),
                        "face_image_url": furl,
                        "face_sha256": fhash,
                        "quality": cand.get("quality"),
                        "face_confidence": cand.get("face_confidence"),
                    })

            duration = round(data["last_seen_time"] - data["first_seen_time"], 2)
            avg_score = round(float(np.mean(data["all_scores"])), 1) if data["all_scores"] else 0.0

            clean_summary = {
                "track_id": track_id,
                "status_label": status_label,
                "first_seen_time": round(data["first_seen_time"], 2),
                "last_seen_time": round(data["last_seen_time"], 2),
                "duration_seconds": duration,
                "total_detections": data["total_detections"],
                "best_frame_idx": data["best_frame_idx"],
                "best_timestamp": round(data["best_timestamp"], 2),
                "best_score": data["best_score"],
                "has_real_face": has_face,
                "face_confidence": data.get("best_face_confidence"),
                "used_clahe": bool(data.get("best_used_clahe", False)),
                "average_score": avg_score,
                "quality": data["best_quality"],
                "person_bbox": data["best_person_bbox"],
                "face_bbox": data["best_face_bbox"] if has_face else None,
                "landmarks": data.get("best_landmarks") if has_face else None,
                "face_image_url": face_image_url,
                "crop_url": face_image_url,
                "top_faces": top_faces_meta,
                "clean_full_frame_url": f"{relative_url_prefix}/{clean_full_filename}".replace("//", "/"),
                "full_frame_url": f"{relative_url_prefix}/{annotated_full_filename}".replace("//", "/"),
                "face_sha256": face_sha256,
                "clean_full_frame_sha256": clean_full_sha256,
                "full_frame_sha256": full_frame_sha256,
                "consolidated_track_ids": data.get("consolidated_track_ids", [track_id]),
            }
            finalized_tracks.append(clean_summary)

        finalized_tracks.sort(key=lambda x: (x["has_real_face"], x["best_score"]), reverse=True)
        return finalized_tracks

    @staticmethod
    def _compute_sha256(filepath: str) -> str:
        if not os.path.exists(filepath):
            return ""
        h = hashlib.sha256()
        with open(filepath, "rb") as f:
            for chunk in iter(lambda: f.read(1048576), b""):
                h.update(chunk)
        return h.hexdigest()
