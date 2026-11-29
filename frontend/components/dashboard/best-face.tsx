import { useState } from 'react'
import Image from 'next/image'
import { Download, Maximize2, ExternalLink, ScanFace, UserX } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { API_BASE_URL } from '@/lib/config'
import { formatTimestamp, type EvidenceTrack } from '@/lib/dashboard-data'
import { SectionHeader } from './section-header'

export function BestFace({ loading, track }: { loading: boolean; track?: EvidenceTrack | null }) {
  const [showFullModal, setShowFullModal] = useState(false)

  const hasFace = Boolean(track?.has_real_face)
  const imgSrc = hasFace && track?.crop_url ? `${API_BASE_URL}${track.crop_url}` : ''
  const fullSrc = track?.full_frame_url ? `${API_BASE_URL}${track.full_frame_url}` : imgSrc
  const cleanFullSrc = track?.clean_full_frame_url ? `${API_BASE_URL}${track.clean_full_frame_url}` : fullSrc

  const details = track
    ? [
        { label: 'Timestamp', value: formatTimestamp(track.best_timestamp) },
        { label: 'Track ID', value: `Track #${track.track_id}` },
        {
          label: 'Biometric Status',
          value: hasFace ? 'Confirmed Face (needs human review)' : 'Person only, no face detected',
        },
        {
          label: 'Quality Score',
          value: hasFace ? `${(track.quality_score * 100).toFixed(1)}%` : '—',
          bar: hasFace ? track.quality_score : undefined,
        },
        {
          label: 'Sharpness (Denoised)',
          value: hasFace ? track.sharpness_score.toFixed(2) : '—',
          bar: hasFace ? Math.min(1.0, track.sharpness_score) : undefined,
        },
        {
          label: 'Exposure Balance',
          value: hasFace ? track.exposure_score.toFixed(2) : '—',
          bar: hasFace ? Math.min(1.0, track.exposure_score) : undefined,
        },
        {
          label: 'Face Size Score',
          value: hasFace ? track.resolution_score.toFixed(2) : '—',
          bar: hasFace ? Math.min(1.0, track.resolution_score) : undefined,
        },
        {
          label: 'Pose / Landmarks',
          value:
            hasFace && typeof track.pose_score === 'number'
              ? `${Math.round(track.pose_score * 100)}%`
              : 'Not assessed',
          bar: hasFace && typeof track.pose_score === 'number' ? Math.min(1.0, track.pose_score) : undefined,
        },
      ]
    : []

  const trackBadge = track
    ? hasFace
      ? `T-${track.track_id} · ${(track.quality_score * 100).toFixed(0)}%`
      : `T-${track.track_id} · No Face`
    : ''

  const handleExport = () => {
    const targetUrl = imgSrc || cleanFullSrc
    if (!targetUrl) return
    const link = document.createElement('a')
    link.href = targetUrl
    link.download = hasFace
      ? `kestral_evidence_track_${track?.track_id || 'best'}.jpg`
      : `kestral_person_frame_${track?.track_id || 'track'}.jpg`
    link.target = '_blank'
    document.body.appendChild(link)
    link.click()
    document.body.removeChild(link)
  }

  return (
    <section aria-labelledby="best-face-heading" className="flex flex-col gap-4">
      <div id="best-face-heading">
        <SectionHeader title="Best Face" description="Highest quality verified face selected across tracks" />
      </div>

      {!track && !loading ? (
        <div className="flex flex-col items-center justify-center rounded-xl border border-dashed bg-card/50 p-8 text-center min-h-[220px]">
          <ScanFace className="size-10 text-muted-foreground/40 mb-2" />
          <h4 className="text-sm font-semibold text-foreground">No Evidence Track Selected</h4>
          <p className="mt-1 text-xs text-muted-foreground max-w-xs">
            Upload and process a surveillance video to isolate verified biometric face captures.
          </p>
        </div>
      ) : (
        <div className="grid gap-4 md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)] xl:grid-cols-1 2xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
          <div className="relative aspect-square overflow-hidden rounded-xl bg-card border flex items-center justify-center">
            {loading ? (
              <Skeleton className="size-full rounded-none" />
            ) : imgSrc ? (
              <>
                <Image
                  src={imgSrc}
                  alt={`Best evidence frame: close-up for track ${track?.track_id}`}
                  fill
                  sizes="(min-width: 1280px) 30vw, (min-width: 768px) 50vw, 100vw"
                  className="object-cover"
                  unoptimized
                />
                <div className="pointer-events-none absolute inset-[18%] rounded-lg border-2 border-primary/80" aria-hidden="true" />
                <Badge className="absolute top-3 left-3 font-mono">{trackBadge}</Badge>
              </>
            ) : (
              <div className="flex flex-col items-center justify-center p-6 text-center">
                <UserX className="size-10 text-amber-500/70 mb-2" />
                <p className="text-sm font-semibold text-foreground">Person only, no face detected</p>
                <p className="mt-1 text-xs text-muted-foreground">
                  No guessed head crop generated. Click &ldquo;View Frame&rdquo; to inspect the full context frame.
                </p>
                <Badge variant="outline" className="mt-3 font-mono text-xs">{trackBadge}</Badge>
              </div>
            )}
          </div>

          <div className="flex flex-col rounded-xl bg-card p-5 border">
            <dl className="flex flex-1 flex-col divide-y divide-border/60">
              {details.map((item) => (
                <div key={item.label} className="flex items-center justify-between gap-4 py-2 first:pt-0">
                  <dt className="text-sm text-muted-foreground">{item.label}</dt>
                  <dd className="flex items-center gap-3">
                    {loading ? (
                      <Skeleton className="h-4 w-16" />
                    ) : (
                      <>
                        {item.bar !== undefined && (
                          <span className="hidden h-1 w-16 overflow-hidden rounded-full bg-muted sm:block" aria-hidden="true">
                            <span className="block h-full rounded-full bg-primary" style={{ width: `${Math.min(100, item.bar * 100)}%` }} />
                          </span>
                        )}
                        <span className="text-sm font-medium tabular-nums">{item.value}</span>
                      </>
                    )}
                  </dd>
                </div>
              ))}
            </dl>
            {track?.quality?.reason && !loading && (
              <p className="mt-2 text-[11px] text-muted-foreground border-t pt-2">
                {track.quality.reason}
              </p>
            )}
            <div className="mt-4 grid grid-cols-2 gap-2">
              <Button
                variant="outline"
                disabled={loading || !track}
                onClick={() => setShowFullModal(true)}
              >
                <Maximize2 data-icon="inline-start" />
                View Frame
              </Button>
              <Button disabled={loading || !track} onClick={handleExport}>
                <Download data-icon="inline-start" />
                {hasFace ? 'Export Face' : 'Export Frame'}
              </Button>
            </div>
          </div>
        </div>
      )}

      {showFullModal && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-sm"
          onClick={() => setShowFullModal(false)}
        >
          <div
            className="relative max-h-[90vh] max-w-4xl overflow-hidden rounded-2xl bg-card border p-4 shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-3 flex items-center justify-between">
              <h3 className="text-base font-semibold">
                Full Surveillance Frame {track ? `(Track #${track.track_id} · Frame #${track.best_frame_idx})` : ''}
              </h3>
              <div className="flex gap-2">
                {cleanFullSrc && (
                  <Button size="sm" variant="outline" onClick={() => window.open(cleanFullSrc, '_blank')}>
                    <ExternalLink className="size-4" /> Clean Original
                  </Button>
                )}
                <Button size="sm" variant="outline" onClick={() => window.open(fullSrc, '_blank')}>
                  <ExternalLink className="size-4" /> Annotated
                </Button>
                <Button size="sm" variant="ghost" onClick={() => setShowFullModal(false)}>
                  Close
                </Button>
              </div>
            </div>
            <div className="relative aspect-video max-h-[70vh] w-full overflow-hidden rounded-xl bg-black">
              <Image
                src={fullSrc}
                alt="Full frame surveillance evidence"
                fill
                sizes="100vw"
                className="object-contain"
                unoptimized
              />
            </div>
          </div>
        </div>
      )}
    </section>
  )
}
