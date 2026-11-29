"""
Kestral AI — Biometric Identity Consolidator (Aligned SFace Re-ID).

Consolidates non-overlapping fragmented tracks of the same individual strictly
via aligned OpenCV SFace 128D cosine similarity (alignCrop + feature).
Never merges based solely on clothing color or screen position, never merges
temporally overlapping tracks, and never drops short tracks with verified faces.
"""

from typing import Any, Dict, List, Optional, Tuple
import cv2
import numpy as np

from app.core.config import get_settings
from services.model_registry import load_and_verify_sface, load_and_verify_yunet


class IdentityConsolidator:
    """
    Consolidates non-overlapping fragmented tracks of the same person using
    aligned SFace embeddings at a configurable cosine threshold (default 0.363).
    """

    def __init__(
        self,
        face_sim_threshold: Optional[float] = None,
        sface_model_path: Optional[str] = None,
        yunet_model_path: Optional[str] = None,
    ):
        settings = get_settings()
        self.face_sim_threshold = (
            float(face_sim_threshold)
            if face_sim_threshold is not None
            else float(settings.SFACE_COSINE_THRESHOLD)
        )

        # Strictly load and verify SFace and YuNet models (no silent fallback)
        self.recognizer, self.sface_model_info = load_and_verify_sface(model_path=sface_model_path)
        self.yunet_model, self.yunet_model_info = load_and_verify_yunet(
            model_path=yunet_model_path,
            score_threshold=0.3,
        )
        self.yunet_path = self.yunet_model_info["path"]
        self.model_info = {
            "face_recognizer": self.sface_model_info,
            "face_detector": self.yunet_model_info,
        }

    def _extract_aligned_sface_embedding(
        self,
        face_crop: Optional[np.ndarray],
        full_frame: Optional[np.ndarray] = None,
        raw_yunet: Optional[List[float]] = None,
    ) -> Optional[np.ndarray]:
        """
        Extracts a 128D SFace embedding strictly using alignCrop + feature.
        Never feeds an unaligned resized crop into SFace.
        """
        if full_frame is not None and full_frame.size > 0 and raw_yunet is not None and len(raw_yunet) >= 14:
            face_arr = np.array(raw_yunet[:15], dtype=np.float32)
            aligned = self.recognizer.alignCrop(full_frame, face_arr)
            return self.recognizer.feature(aligned)

        if face_crop is None or face_crop.size == 0:
            return None

        h, w = face_crop.shape[:2]
        if h < 16 or w < 16:
            return None

        max_dim = max(w, h)
        if max_dim < 160:
            scale = min(3.0, 160.0 / max_dim)
            nw, nh = int(round(w * scale)), int(round(h * scale))
            probe_img = cv2.resize(face_crop, (nw, nh), interpolation=cv2.INTER_CUBIC)
        else:
            nw, nh = w, h
            probe_img = face_crop

        self.yunet_model.setInputSize((nw, nh))
        _, faces = self.yunet_model.detect(probe_img)
        if faces is None or len(faces) == 0:
            return None

        best_face = max(faces, key=lambda f: float(f[-1]))
        aligned = self.recognizer.alignCrop(probe_img, best_face)
        return self.recognizer.feature(aligned)

    def _extract_sface_embedding(self, face_crop: Optional[np.ndarray]) -> Optional[np.ndarray]:
        """Backward-compatible helper delegating to aligned SFace extraction."""
        return self._extract_aligned_sface_embedding(face_crop=face_crop)

    def _extract_track_embedding(self, track: Dict[str, Any]) -> Optional[np.ndarray]:
        if not track.get("best_has_real_face"):
            return None
        return self._extract_aligned_sface_embedding(
            face_crop=track.get("best_face_crop"),
            full_frame=track.get("best_full_frame"),
            raw_yunet=track.get("best_raw_yunet"),
        )

    def _compare_appearance(
        self,
        t1: Dict[str, Any],
        t2: Dict[str, Any],
        emb1: Optional[np.ndarray] = None,
        emb2: Optional[np.ndarray] = None,
    ) -> Tuple[bool, float, str]:
        """
        Determines whether two non-overlapping tracks belong to the same person
        strictly via aligned SFace cosine similarity.
        """
        start1, end1 = float(t1["first_seen_time"]), float(t1["last_seen_time"])
        start2, end2 = float(t2["first_seen_time"]), float(t2["last_seen_time"])
        overlap = min(end1, end2) - max(start1, start2)

        # Two tracks appearing at the same time can NEVER be merged
        if overlap > 0.0:
            return False, 0.0, "TEMPORAL_OVERLAP"

        if not t1.get("best_has_real_face") or not t2.get("best_has_real_face"):
            return False, 0.0, "NO_VERIFIED_FACE"

        if emb1 is None:
            emb1 = self._extract_track_embedding(t1)
        if emb2 is None:
            emb2 = self._extract_track_embedding(t2)

        if emb1 is None or emb2 is None:
            return False, 0.0, "NO_ALIGNED_FACE_EMBEDDING"

        sface_sim = float(self.recognizer.match(emb1, emb2, cv2.FaceRecognizerSF_FR_COSINE))
        if sface_sim >= self.face_sim_threshold:
            return True, round(sface_sim, 4), "BIOMETRIC_SFACE_MATCH"

        return False, round(sface_sim, 4), "NO_MATCH"

    def consolidate_tracks(self, tracks: Dict[int, Dict[str, Any]]) -> Dict[int, Dict[str, Any]]:
        """
        Consolidates non-overlapping tracks of the same individual using aligned SFace.
        Preserves all short tracks that contain a verified detected face.
        """
        if not tracks or len(tracks) <= 1:
            return tracks

        # Keep every track with a verified face regardless of short duration;
        # only drop transient face-less noise fragments when other tracks exist.
        valid_track_ids = []
        for tid, t in sorted(tracks.items()):
            dur = float(t.get("last_seen_time", 0.0)) - float(t.get("first_seen_time", 0.0))
            dets = int(t.get("total_detections", 1))
            has_face = bool(t.get("best_has_real_face", False))
            if not has_face and dur < 2.0 and dets < 6 and len(tracks) > 2:
                continue
            valid_track_ids.append(tid)

        if not valid_track_ids:
            valid_track_ids = sorted(tracks.keys())

        parent = {tid: tid for tid in valid_track_ids}
        cluster_members: Dict[int, List[int]] = {tid: [tid] for tid in valid_track_ids}

        def find(i: int) -> int:
            if parent[i] == i:
                return i
            parent[i] = find(parent[i])
            return parent[i]

        def union(i: int, j: int) -> None:
            root_i = find(i)
            root_j = find(j)
            if root_i != root_j:
                if root_i < root_j:
                    parent[root_j] = root_i
                    cluster_members[root_i].extend(cluster_members.pop(root_j))
                else:
                    parent[root_i] = root_j
                    cluster_members[root_j].extend(cluster_members.pop(root_i))

        def clusters_temporally_overlap(root_a: int, root_b: int) -> bool:
            members_a = cluster_members.get(root_a, [])
            members_b = cluster_members.get(root_b, [])
            for ma in members_a:
                ta = tracks[ma]
                start_a, end_a = float(ta["first_seen_time"]), float(ta["last_seen_time"])
                for mb in members_b:
                    tb = tracks[mb]
                    ov = min(end_a, float(tb["last_seen_time"])) - max(
                        start_a, float(tb["first_seen_time"])
                    )
                    if ov > 0.0:
                        return True
            return False

        # Precompute aligned SFace embeddings once per track (O(N) instead of O(N^2))
        emb_cache: Dict[int, Optional[np.ndarray]] = {
            tid: self._extract_track_embedding(tracks[tid])
            for tid in valid_track_ids
            if tracks[tid].get("best_has_real_face")
        }

        candidates = []
        face_track_ids = [tid for tid in valid_track_ids if emb_cache.get(tid) is not None]
        for i in range(len(face_track_ids)):
            id_i = face_track_ids[i]
            emb_i = emb_cache[id_i]
            for j in range(i + 1, len(face_track_ids)):
                id_j = face_track_ids[j]
                matched, score, reason = self._compare_appearance(
                    tracks[id_i],
                    tracks[id_j],
                    emb1=emb_i,
                    emb2=emb_cache[id_j],
                )
                if matched:
                    candidates.append((score, id_i, id_j, reason))

        candidates.sort(key=lambda c: c[0], reverse=True)
        for score, id_i, id_j, _ in candidates:
            root_i = find(id_i)
            root_j = find(id_j)
            if root_i != root_j and not clusters_temporally_overlap(root_i, root_j):
                union(id_i, id_j)

        clusters: Dict[int, List[int]] = {}
        for tid in valid_track_ids:
            root = find(tid)
            clusters.setdefault(root, []).append(tid)

        consolidated: Dict[int, Dict[str, Any]] = {}
        for root_id, member_ids in clusters.items():
            if len(member_ids) == 1:
                consolidated[root_id] = tracks[root_id]
                consolidated[root_id]["consolidated_track_ids"] = [root_id]
                continue

            member_tracks = [tracks[m] for m in member_ids]
            best_member = max(
                member_tracks,
                key=lambda t: (1 if t.get("best_has_real_face") else 0, t.get("best_score", 0.0)),
            )

            min_time = min(t["first_seen_time"] for t in member_tracks)
            max_time = max(t["last_seen_time"] for t in member_tracks)
            min_frame = min(t["first_seen_frame"] for t in member_tracks)
            max_frame = max(t["last_seen_frame"] for t in member_tracks)
            total_dets = sum(t["total_detections"] for t in member_tracks)
            all_scores_merged = [s for t in member_tracks for s in t.get("all_scores", [])]
            merged_candidates = [c for t in member_tracks for c in t.get("candidates", [])]

            merged_track = {
                "track_id": root_id,
                "first_seen_frame": min_frame,
                "last_seen_frame": max_frame,
                "first_seen_time": min_time,
                "last_seen_time": max_time,
                "total_detections": total_dets,
                "best_score": best_member["best_score"],
                "best_has_real_face": best_member["best_has_real_face"],
                "best_frame_idx": best_member["best_frame_idx"],
                "best_timestamp": best_member["best_timestamp"],
                "best_person_bbox": best_member["best_person_bbox"],
                "best_face_bbox": best_member["best_face_bbox"],
                "best_landmarks": best_member.get("best_landmarks"),
                "best_raw_yunet": best_member.get("best_raw_yunet"),
                "best_face_confidence": best_member.get("best_face_confidence"),
                "best_used_clahe": best_member.get("best_used_clahe", False),
                "best_quality": best_member.get("best_quality") or best_member.get("quality", {}),
                "best_full_frame": best_member.get("best_full_frame"),
                "best_face_crop": best_member.get("best_face_crop"),
                "all_scores": all_scores_merged,
                "candidates": merged_candidates,
                "consolidated_track_ids": sorted(member_ids),
            }
            consolidated[root_id] = merged_track

        return consolidated
