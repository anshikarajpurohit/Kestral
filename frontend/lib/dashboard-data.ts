export const PIPELINE_STEPS = [
  'Video Upload',
  'Frame Extraction',
  'Person Detection',
  'Tracking',
  'Face Detection',
  'Face Quality',
  'Best Frame',
] as const

export type InvestigationStatus = 'Completed' | 'Processing' | 'Under Review' | 'Flagged'

export type TopFaceCrop = {
  rank: number
  frame_idx: number
  timestamp_sec: number
  score: number
  face_image_url: string
  face_sha256?: string
  face_confidence?: number | null
}

export type EvidenceTrack = {
  track_id: number | string
  status_label?: string
  best_frame_idx: number
  best_timestamp: number
  quality_score: number
  sharpness_score: number
  exposure_score: number
  resolution_score: number
  pose_score?: number | null
  confidence_score?: number | null
  crop_url: string | null
  full_frame_url: string
  clean_full_frame_url?: string
  face_image_url?: string | null
  top_faces?: TopFaceCrop[]
  best_score?: number
  has_confirmed_face?: boolean
  has_real_face?: boolean
  face_confidence?: number | null
  duration_seconds?: number
  first_seen_time?: number
  last_seen_time?: number
  total_detections?: number
  person_bbox?: [number, number, number, number]
  face_bbox?: [number, number, number, number] | null
  quality?: {
    overall_score?: number
    grade?: string
    reason?: string
    rejected?: boolean
    sharpness?: number
    sharpness_normalized?: number
    brightness_score?: number
    contrast_score?: number
    exposure?: number
    resolution_score?: number
    pose_score?: number
    confidence_score?: number
    occlusion_score?: number
    crop_width?: number
    crop_height?: number
    sub_scores?: {
      sharpness?: number
      face_size?: number
      exposure?: number
      pose?: number
      detector_confidence?: number
      occlusion?: number
    }
    flags?: {
      partial_face?: boolean
      likely_covered_lower_face?: boolean
    }
    accessories?: {
      mask?: string
      helmet?: string
      cap?: string
    }
  }
}

export function normalizeEvidenceTrack(t: any): EvidenceTrack {
  const q = t?.quality || {}
  const sub = q.sub_scores || {}
  const hasFace = Boolean(t?.has_real_face ?? t?.has_confirmed_face ?? false)

  const rawScore =
    typeof t?.best_score === 'number'
      ? t.best_score
      : typeof q.overall_score === 'number'
      ? q.overall_score
      : typeof t?.quality_score === 'number'
      ? t.quality_score * (t.quality_score <= 1 ? 100 : 1)
      : 0

  const normQuality = rawScore > 1 ? rawScore / 100 : rawScore

  const sharpnessVal =
    typeof sub.sharpness === 'number'
      ? sub.sharpness / 100
      : typeof q.sharpness_normalized === 'number'
      ? q.sharpness_normalized / 100
      : typeof t?.sharpness_score === 'number'
      ? t.sharpness_score
      : 0

  const exposureVal =
    typeof sub.exposure === 'number'
      ? sub.exposure / 100
      : typeof q.brightness_score === 'number'
      ? q.brightness_score / 100
      : typeof t?.exposure_score === 'number'
      ? t.exposure_score
      : 0

  const resolutionVal =
    typeof sub.face_size === 'number'
      ? sub.face_size / 100
      : typeof q.resolution_score === 'number'
      ? q.resolution_score / 100
      : typeof t?.resolution_score === 'number'
      ? t.resolution_score
      : 0

  const poseVal =
    typeof sub.pose === 'number'
      ? sub.pose / 100
      : typeof q.pose_score === 'number'
      ? q.pose_score / 100
      : null

  const confVal =
    typeof sub.detector_confidence === 'number'
      ? sub.detector_confidence / 100
      : typeof t?.face_confidence === 'number'
      ? t.face_confidence
      : null

  const faceImg = hasFace ? t?.face_image_url || t?.crop_url || null : null

  return {
    track_id: t.track_id,
    status_label: t.status_label || (hasFace ? 'face detected' : 'person only, no face detected'),
    best_frame_idx: t.best_frame_idx || 0,
    best_timestamp: t.best_timestamp || 0,
    quality_score: normQuality,
    sharpness_score: sharpnessVal,
    exposure_score: exposureVal,
    resolution_score: resolutionVal,
    pose_score: poseVal,
    confidence_score: confVal,
    crop_url: faceImg,
    face_image_url: faceImg,
    full_frame_url: t.full_frame_url || '',
    clean_full_frame_url: t.clean_full_frame_url || t.full_frame_url || '',
    top_faces: Array.isArray(t.top_faces) ? t.top_faces : [],
    best_score: Math.round(rawScore * 10) / 10,
    has_confirmed_face: hasFace,
    has_real_face: hasFace,
    face_confidence: t.face_confidence ?? null,
    duration_seconds: t.duration_seconds,
    first_seen_time: t.first_seen_time,
    last_seen_time: t.last_seen_time,
    total_detections: t.total_detections,
    person_bbox: t.person_bbox,
    face_bbox: hasFace ? t.face_bbox : null,
    quality: q,
  }
}

export type SurveillanceEventSummary = {
  event_type: string
  video_timestamp_sec: number
  source_frame: number
  track_id: number
  zone_name?: string
  confidence?: number
}

export type FFmpegMetadata = {
  available?: boolean
  transcoded?: boolean
  status?: string
  source_codec?: string
  source_container?: string
  preview_codec?: string
  error?: string | null
}

export type VideoAnalysisResult = {
  task_id: string
  filename: string
  video_url?: string
  original_video_url?: string
  fps?: number
  resolution?: string
  ffmpeg?: FFmpegMetadata
  events?: SurveillanceEventSummary[]
  summary: {
    total_frames: number
    processed_frames: number
    duration_seconds: number
    unique_persons_tracked: number
    high_quality_evidence_count: number
    average_best_quality: number
    events_count?: number
  }
  evidence_tracks: EvidenceTrack[]
}

export type Investigation = {
  id: string
  atm: string
  status: InvestigationStatus
  date: string
  faces: number
  result?: VideoAnalysisResult
}

export const RECENT_INVESTIGATIONS: Investigation[] = []

export type FaceDetection = {
  trackId: string
  seconds: number
  quality: number
}

export const VIDEO_DURATION_SECONDS = 0

export const FACE_DETECTIONS: FaceDetection[] = []

export function formatTimestamp(totalSeconds: number) {
  if (!Number.isFinite(totalSeconds) || totalSeconds < 0) return '00:00'
  const s = Math.max(0, Math.floor(totalSeconds))
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  const sec = s % 60
  const pad = (n: number) => n.toString().padStart(2, '0')
  return h > 0 ? `${pad(h)}:${pad(m)}:${pad(sec)}` : `${pad(m)}:${pad(sec)}`
}
