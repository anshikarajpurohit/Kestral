'use client'

import { useState, useEffect, useRef, useCallback } from 'react'
import Image from 'next/image'
import axios from 'axios'
import { Play, AlertTriangle, Loader2, Film } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { API_BASE_URL } from '@/lib/config'
import { formatTimestamp, VIDEO_DURATION_SECONDS, type VideoAnalysisResult } from '@/lib/dashboard-data'
import { SectionHeader } from './section-header'

export type UploadedVideo = {
  name: string
  url: string
  uploadedAt: Date
}

type Metadata = { duration: string; resolution: string; fps: string; uploadTime: string }

const SAMPLE_METADATA: Metadata = {
  duration: formatTimestamp(VIDEO_DURATION_SECONDS),
  resolution: '1920 × 1080',
  fps: '25 fps',
  uploadTime: 'Oct 14, 09:42',
}

function formatUploadTime(date: Date) {
  return date.toLocaleString('en-US', { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false })
}

export function VideoPreview({
  video,
  result,
  taskId,
  isProcessing = false,
  onPreviewTranscoded,
}: {
  video: UploadedVideo | null
  result?: VideoAnalysisResult | null
  taskId?: string | null
  isProcessing?: boolean
  onPreviewTranscoded?: (newUrl: string, ffmpegMeta?: any) => void
}) {
  const [loadedMeta, setLoadedMeta] = useState<{ url: string; duration: string; resolution: string } | null>(null)
  const [playbackError, setPlaybackError] = useState<string | null>(null)
  const [transcoding, setTranscoding] = useState(false)
  const autoTriedTasksRef = useRef<Set<string>>(new Set())

  const effectiveTaskId = result?.task_id || taskId || null

  useEffect(() => {
    setPlaybackError(null)
  }, [video?.url])

  const fallbackDuration = result?.summary?.duration_seconds
    ? formatTimestamp(result.summary.duration_seconds)
    : '—'
  const fallbackResolution = result?.resolution
    ? result.resolution.replace('x', ' × ')
    : '—'
  const realFps = result?.fps ? `${result.fps} fps` : '25 fps'

  const metadata: Metadata = video
    ? {
        duration: loadedMeta?.url === video.url ? loadedMeta.duration : fallbackDuration,
        resolution: loadedMeta?.url === video.url ? loadedMeta.resolution : fallbackResolution,
        fps: realFps,
        uploadTime: formatUploadTime(video.uploadedAt),
      }
    : SAMPLE_METADATA

  const handleTranscodePreview = useCallback(async (targetTaskId?: string | null) => {
    const tid = targetTaskId || effectiveTaskId
    if (!tid) return
    try {
      setTranscoding(true)
      setPlaybackError(null)
      const res = await axios.post(`${API_BASE_URL}/api/tasks/${tid}/transcode-preview`, {}, { timeout: 300000 })
      if (res.data?.video_url) {
        onPreviewTranscoded?.(res.data.video_url, res.data.ffmpeg)
      }
    } catch (err: any) {
      setPlaybackError(err?.response?.data?.detail || err.message || 'FFmpeg preview transcode failed')
    } finally {
      setTranscoding(false)
    }
  }, [effectiveTaskId, onPreviewTranscoded])

  const isAviOrHevc = Boolean(video?.name?.toLowerCase().endsWith('.avi') && !video.url.endsWith('_preview.mp4'))

  // Automatically transcode incompatible AVI/HEVC previews via FFmpeg when a taskId is known
  useEffect(() => {
    if (!effectiveTaskId || isProcessing || transcoding) return
    if (video?.url?.endsWith('_preview.mp4')) return
    if (!(playbackError || isAviOrHevc)) return
    if (autoTriedTasksRef.current.has(effectiveTaskId)) return
    autoTriedTasksRef.current.add(effectiveTaskId)
    void handleTranscodePreview(effectiveTaskId)
  }, [effectiveTaskId, isProcessing, transcoding, video?.url, playbackError, isAviOrHevc, handleTranscodePreview])

  const items = [
    { label: 'Duration', value: metadata.duration },
    { label: 'Resolution', value: metadata.resolution },
    { label: 'FPS', value: metadata.fps },
    { label: 'Upload Time', value: metadata.uploadTime },
  ]

  const preparingPreview = (playbackError || isAviOrHevc) && (transcoding || (isProcessing && !video?.url?.endsWith('_preview.mp4')))

  return (
    <section aria-labelledby="preview-heading" className="flex flex-col gap-4">
      <div id="preview-heading">
        <SectionHeader
          title="Video Preview"
          description={video ? video.name : 'CAM-02_ATM-114_2026-10-14.mp4'}
          action={
            <div className="flex items-center gap-2">
              {result?.ffmpeg?.transcoded && (
                <Badge variant="outline" className="gap-1.5 border-cyan-500/30 bg-cyan-500/10 font-mono text-[11px] text-cyan-500">
                  <Film className="size-3" />
                  FFmpeg H.264
                </Badge>
              )}
              <Badge variant="secondary" className="gap-1.5">
                <span className="size-1.5 rounded-full bg-success" aria-hidden="true" />
                Source verified
              </Badge>
            </div>
          }
        />
      </div>

      <div className="overflow-hidden rounded-xl bg-card border">
        <div className="relative aspect-video w-full bg-black">
          {video ? (
            <>
              <video
                key={video.url}
                src={video.url.startsWith('http') || video.url.startsWith('blob:') ? video.url : `${API_BASE_URL}${video.url}`}
                controls
                playsInline
                preload="metadata"
                className="size-full object-contain"
                onLoadedMetadata={(e) => {
                  const el = e.currentTarget
                  setPlaybackError(null)
                  setLoadedMeta({
                    url: video.url,
                    duration: formatTimestamp(el.duration),
                    resolution: el.videoWidth ? `${el.videoWidth} × ${el.videoHeight}` : fallbackResolution,
                  })
                }}
                onError={() => {
                  setPlaybackError('Browser could not decode this video codec/container natively (e.g. AVI or HEVC). Convert via FFmpeg for H.264 playback.')
                }}
              >
                <track kind="captions" />
              </video>

              {(playbackError || isAviOrHevc) && (
                <div className="absolute inset-0 flex flex-col items-center justify-center gap-3 bg-black/85 p-6 text-center text-white backdrop-blur-sm">
                  {preparingPreview ? (
                    <>
                      <Loader2 className="size-8 animate-spin text-cyan-400" />
                      <div className="max-w-md space-y-1">
                        <p className="text-sm font-semibold">Preparing H.264 Browser Preview (FFmpeg)</p>
                        <p className="text-xs text-zinc-300">
                          Converting native surveillance stream (HEVC / AVI) into browser-playable H.264 MP4 automatically...
                        </p>
                      </div>
                    </>
                  ) : (
                    <>
                      <AlertTriangle className="size-8 text-amber-400" />
                      <div className="max-w-md space-y-1">
                        <p className="text-sm font-semibold">Browser Video Preview Incompatible</p>
                        <p className="text-xs text-zinc-300">
                          {playbackError || 'AVI / HEVC surveillance streams require FFmpeg H.264 transcoding for browser playback.'}
                        </p>
                      </div>
                      {effectiveTaskId && (
                        <Button
                          size="sm"
                          disabled={transcoding}
                          onClick={() => handleTranscodePreview(effectiveTaskId)}
                          className="gap-2 bg-cyan-600 text-white hover:bg-cyan-500"
                        >
                          <Film className="size-4" />
                          Convert to H.264 Preview (FFmpeg)
                        </Button>
                      )}
                    </>
                  )}
                </div>
              )}
            </>
          ) : (
            <>
              <Image
                src="/images/atm-cctv.png"
                alt="CCTV footage of a person using an ATM at night"
                fill
                priority
                sizes="(min-width: 1280px) 60vw, 100vw"
                className="object-cover"
              />
              <div className="absolute top-3 left-3 flex items-center gap-2 rounded-md bg-black/60 px-2 py-1 font-mono text-[11px] text-white/90 backdrop-blur-sm">
                <span className="size-1.5 rounded-full bg-red-500" aria-hidden="true" />
                CAM-02 · 2026-10-14 02:13:44
              </div>
              <div className="absolute inset-0 flex items-center justify-center">
                <span className="flex size-14 items-center justify-center rounded-full bg-black/50 text-white backdrop-blur-sm">
                  <Play className="ml-0.5 size-6 fill-current" aria-hidden="true" />
                  <span className="sr-only">Sample footage preview</span>
                </span>
              </div>
            </>
          )}
        </div>

        <dl className="grid grid-cols-2 gap-px bg-border/60 md:grid-cols-4">
          {items.map((item) => (
            <div key={item.label} className="bg-card px-5 py-4">
              <dt className="text-xs text-muted-foreground">{item.label}</dt>
              <dd className="mt-1 text-sm font-medium tabular-nums">{item.value}</dd>
            </div>
          ))}
        </dl>
      </div>
    </section>
  )
}
