"""
Kestral AI — FFmpeg Media Inspection & Browser-Compatible Transcoding Service.

Provides FFprobe metadata extraction, browser-playable H.264/MP4 preview generation
for legacy/CCTV codecs (HEVC, AVI, MPEG-4, MKV), and fast FFmpeg clip slicing while
preserving original forensic uploads unmodified for SHA-256 integrity checks.
"""

import json
import os
import shutil
import subprocess
from typing import Any, Dict, Optional


class FFmpegService:
    """Wrapper around ffmpeg/ffprobe binaries for browser-ready forensic video playback."""

    BROWSER_PLAYABLE_CODECS = {"h264", "avc1", "vp8", "vp9", "av1"}

    @staticmethod
    def get_binaries() -> Dict[str, Optional[str]]:
        return {
            "ffmpeg": shutil.which("ffmpeg"),
            "ffprobe": shutil.which("ffprobe"),
        }

    @classmethod
    def get_status(cls) -> Dict[str, Any]:
        bins = cls.get_binaries()
        version = None
        if bins["ffmpeg"]:
            try:
                res = subprocess.run(
                    [bins["ffmpeg"], "-version"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                if res.returncode == 0 and res.stdout:
                    version = res.stdout.splitlines()[0].strip()
            except Exception:
                pass
        return {
            "available": bool(bins["ffmpeg"]),
            "ffmpeg_path": bins["ffmpeg"],
            "ffprobe_path": bins["ffprobe"],
            "version": version,
            "target_codec": "h264 (libx264 + yuv420p + faststart)",
        }

    @classmethod
    def probe_video(cls, video_path: str) -> Dict[str, Any]:
        """Inspects container, video codec, dimensions, FPS, and browser compatibility."""
        bins = cls.get_binaries()
        ext = os.path.splitext(video_path)[1].lower()
        info: Dict[str, Any] = {
            "codec": "unknown",
            "container": ext.lstrip(".") or "unknown",
            "width": 0,
            "height": 0,
            "fps": 0.0,
            "duration": 0.0,
            "has_audio": False,
            "browser_playable": False,
            "needs_transcode": True,
        }
        if not bins["ffprobe"] or not os.path.exists(video_path):
            return info

        try:
            cmd = [
                bins["ffprobe"],
                "-v",
                "quiet",
                "-print_format",
                "json",
                "-show_format",
                "-show_streams",
                video_path,
            ]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
            if res.returncode != 0 or not res.stdout:
                return info

            payload = json.loads(res.stdout)
            fmt = payload.get("format", {})
            streams = payload.get("streams", [])

            video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
            audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

            if video_stream:
                codec = (video_stream.get("codec_name") or "unknown").lower()
                pix_fmt = (video_stream.get("pix_fmt") or "").lower()
                fps_raw = video_stream.get("r_frame_rate") or video_stream.get("avg_frame_rate") or "0/1"
                fps_val = 0.0
                if "/" in fps_raw:
                    num, den = fps_raw.split("/", 1)
                    try:
                        fps_val = round(float(num) / max(1.0, float(den)), 2)
                    except Exception:
                        fps_val = 0.0

                duration_raw = fmt.get("duration") or video_stream.get("duration") or 0.0
                try:
                    duration_val = round(float(duration_raw), 2)
                except Exception:
                    duration_val = 0.0

                fmt_name = (fmt.get("format_name") or "").lower()
                is_mp4_container = ext == ".mp4" and ("mp4" in fmt_name or "mov" in fmt_name)
                is_h264 = codec in {"h264", "avc1"} and (not pix_fmt or "yuv420" in pix_fmt)
                is_webm = ext == ".webm" and codec in {"vp8", "vp9", "av1"}
                playable = bool((is_mp4_container and is_h264) or is_webm)

                info.update({
                    "codec": codec,
                    "pix_fmt": pix_fmt or "unknown",
                    "container": fmt_name or ext.lstrip("."),
                    "width": int(video_stream.get("width") or 0),
                    "height": int(video_stream.get("height") or 0),
                    "fps": fps_val,
                    "duration": duration_val,
                    "has_audio": audio_stream is not None,
                    "browser_playable": playable,
                    "needs_transcode": not playable,
                })
        except Exception:
            pass

        return info

    @classmethod
    def ensure_browser_preview(
        cls,
        video_path: str,
        preview_output_path: str,
        timeout_sec: int = 300,
    ) -> Dict[str, Any]:
        """
        Ensures a browser-playable H.264 MP4 preview exists at `preview_output_path`
        without modifying `video_path` (preserving SHA-256 integrity of raw upload).
        """
        probe = cls.probe_video(video_path)
        if probe["browser_playable"]:
            return {
                "status": "native_playable",
                "transcoded": False,
                "output_path": video_path,
                "probe": probe,
            }

        if os.path.exists(preview_output_path) and os.path.getsize(preview_output_path) > 0:
            return {
                "status": "cached_preview",
                "transcoded": True,
                "output_path": preview_output_path,
                "probe": cls.probe_video(preview_output_path),
                "source_probe": probe,
            }

        bins = cls.get_binaries()
        if not bins["ffmpeg"]:
            return {
                "status": "ffmpeg_missing",
                "transcoded": False,
                "output_path": video_path,
                "probe": probe,
                "error": "ffmpeg binary not found in PATH",
            }

        os.makedirs(os.path.dirname(preview_output_path), exist_ok=True)
        tmp_out = f"{preview_output_path}.tmp.mp4"
        if os.path.exists(tmp_out):
            os.remove(tmp_out)

        base_cmd = [
            bins["ffmpeg"],
            "-y",
            "-i",
            video_path,
            "-vf",
            "scale=trunc(iw/2)*2:trunc(ih/2)*2",
            "-c:v",
            "libx264",
            "-profile:v",
            "main",
            "-level",
            "4.0",
            "-preset",
            "veryfast",
            "-crf",
            "23",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
        ]

        # Try with AAC audio first when audio exists, fallback to video-only (-an)
        attempts = [base_cmd + ["-c:a", "aac", "-b:a", "128k", tmp_out], base_cmd + ["-an", tmp_out]]
        if not probe.get("has_audio"):
            attempts = [base_cmd + ["-an", tmp_out]]

        last_err = ""
        for cmd in attempts:
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_sec)
                if proc.returncode == 0 and os.path.exists(tmp_out) and os.path.getsize(tmp_out) > 0:
                    os.replace(tmp_out, preview_output_path)
                    return {
                        "status": "transcoded",
                        "transcoded": True,
                        "output_path": preview_output_path,
                        "probe": cls.probe_video(preview_output_path),
                        "source_probe": probe,
                    }
                last_err = (proc.stderr or "")[-400:]
            except Exception as exc:
                last_err = str(exc)

        if os.path.exists(tmp_out):
            os.remove(tmp_out)

        return {
            "status": "transcode_failed",
            "transcoded": False,
            "output_path": video_path,
            "probe": probe,
            "error": last_err or "FFmpeg transcoding failed",
        }

    @classmethod
    def slice_h264_clip(
        cls,
        video_path: str,
        start_sec: float,
        duration_sec: float,
        output_path: str,
        timeout_sec: int = 120,
    ) -> bool:
        """Extracts a browser-playable H.264 MP4 clip slice via FFmpeg."""
        bins = cls.get_binaries()
        if not bins["ffmpeg"] or not os.path.exists(video_path) or duration_sec <= 0:
            return False

        os.makedirs(os.path.dirname(output_path), exist_ok=True)
        tmp_out = f"{output_path}.tmp.mp4"
        if os.path.exists(tmp_out):
            os.remove(tmp_out)

        cmd = [
            bins["ffmpeg"],
            "-y",
            "-ss",
            f"{max(0.0, start_sec):.3f}",
            "-i",
            video_path,
            "-t",
            f"{duration_sec:.3f}",
            "-vf",
            "scale=trunc(iw/2)*2:trunc(ih/2)*2",
            "-c:v",
            "libx264",
            "-profile:v",
            "main",
            "-level",
            "4.0",
            "-preset",
            "veryfast",
            "-crf",
            "22",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            "-an",
            tmp_out,
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_sec)
            if proc.returncode == 0 and os.path.exists(tmp_out) and os.path.getsize(tmp_out) > 0:
                os.replace(tmp_out, output_path)
                return True
        except Exception:
            pass

        if os.path.exists(tmp_out):
            os.remove(tmp_out)
        return False
