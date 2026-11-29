import { Skeleton } from '@/components/ui/skeleton'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import {
  formatTimestamp,
  VIDEO_DURATION_SECONDS,
  type EvidenceTrack,
  type SurveillanceEventSummary,
} from '@/lib/dashboard-data'
import { cn } from '@/lib/utils'
import { SectionHeader } from './section-header'

const TICKS = [0, 0.25, 0.5, 0.75, 1]

export function DetectionTimeline({
  loading,
  tracks,
  duration,
  events,
  onSelectTrack,
}: {
  loading: boolean
  tracks?: EvidenceTrack[] | null
  duration?: number
  events?: SurveillanceEventSummary[] | null
  onSelectTrack?: (track: EvidenceTrack) => void
}) {
  const hasRealTracks = Boolean(tracks && tracks.length > 0)
  const hasEvents = Boolean(events && events.length > 0)
  const maxTrackTime = hasRealTracks
    ? Math.max(...tracks!.map((t) => Math.max(t.best_timestamp || 0, t.last_seen_time || 0)), 1)
    : 0
  const maxEventTime = hasEvents ? Math.max(...events!.map((e) => e.video_timestamp_sec || 0), 1) : 0
  const maxTime = duration && duration > 0 ? duration : Math.max(maxTrackTime, maxEventTime, VIDEO_DURATION_SECONDS)
  const totalDuration = Math.max(1, maxTime)

  const detections = hasRealTracks
    ? tracks!.map((t) => ({
        track: t,
        trackId: `T-${t.track_id}`,
        seconds: Number.isFinite(t.best_timestamp) ? t.best_timestamp : 0,
        firstSeen: t.first_seen_time,
        lastSeen: t.last_seen_time,
        quality: t.quality_score,
        isBest: false,
      }))
    : []

  // Find best quality item
  let highestQuality = -1
  let bestIdx = -1
  detections.forEach((d, idx) => {
    if (d.quality > highestQuality) {
      highestQuality = d.quality
      bestIdx = idx
    }
  })
  if (bestIdx >= 0) {
    detections[bestIdx].isBest = true
  }

  const tracksCount = hasRealTracks ? tracks!.length : 0

  return (
    <section aria-labelledby="timeline-heading" className="flex flex-col gap-4">
      <div id="timeline-heading">
        <SectionHeader
          title="Timeline"
          description={`${detections.length} face detections across ${tracksCount} tracks${hasEvents ? ` · ${events!.length} zone events` : ''}`}
          action={
            <div className="flex items-center gap-4 text-xs text-muted-foreground">
              <span className="flex items-center gap-1.5">
                <span className="size-2 rounded-full bg-primary/60" aria-hidden="true" />
                Face detected
              </span>
              <span className="flex items-center gap-1.5">
                <span className="size-2.5 rounded-full bg-primary ring-2 ring-primary/30" aria-hidden="true" />
                Best frame
              </span>
            </div>
          }
        />
      </div>

      <div className="rounded-xl bg-card px-6 pt-8 pb-5 border">
        {loading ? (
          <div className="flex flex-col gap-4">
            <Skeleton className="h-2 w-full" />
            <div className="flex justify-between">
              {TICKS.map((t) => (
                <Skeleton key={t} className="h-3 w-10" />
              ))}
            </div>
          </div>
        ) : (
          <>
            <div className="relative h-2 rounded-full bg-muted">
              <ul aria-label="Face detections">
                {detections.map((d, index) => {
                  const leftPct = Math.min(100, Math.max(0, (d.seconds / totalDuration) * 100))
                  return (
                    <li
                      key={`${d.trackId}-${d.seconds}-${index}`}
                      className="absolute top-1/2 -translate-x-1/2 -translate-y-1/2"
                      style={{ left: `${leftPct}%` }}
                    >
                      <Tooltip>
                        <TooltipTrigger
                          render={
                            <button
                              type="button"
                              onClick={() => onSelectTrack?.(d.track)}
                              aria-label={`${d.trackId} at ${formatTimestamp(d.seconds)}, quality ${d.quality.toFixed(2)}${d.isBest ? ', best frame' : ''}`}
                              className={cn(
                                'block rounded-full bg-primary transition-transform outline-none hover:scale-125 focus-visible:ring-2 focus-visible:ring-ring',
                                d.isBest ? 'size-4 ring-4 ring-primary/25' : 'size-2.5 opacity-70 hover:opacity-100',
                              )}
                            />
                          }
                        />
                        <TooltipContent>
                          <span className="font-mono">
                            {d.trackId} · Best {formatTimestamp(d.seconds)}
                            {d.firstSeen !== undefined && d.lastSeen !== undefined
                              ? ` (${formatTimestamp(d.firstSeen)}–${formatTimestamp(d.lastSeen)})`
                              : ''}
                            {' · '}Q {(d.quality * 100).toFixed(0)}%
                            {d.isBest ? ' (Best Frame)' : ''}
                          </span>
                        </TooltipContent>
                      </Tooltip>
                    </li>
                  )
                })}
              </ul>
            </div>
            <div className="mt-4 flex justify-between font-mono text-[11px] text-muted-foreground tabular-nums">
              {TICKS.map((t) => (
                <span key={t}>{formatTimestamp(totalDuration * t)}</span>
              ))}
            </div>

            {detections.length > 0 && (
              <div className="mt-4 flex flex-wrap gap-2 border-t pt-3">
                {detections.map((d, index) => (
                  <button
                    key={`chip-${d.trackId}-${index}`}
                    type="button"
                    onClick={() => onSelectTrack?.(d.track)}
                    className={cn(
                      'inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 font-mono text-[11px] transition-colors hover:border-primary/50 hover:bg-primary/5',
                      d.isBest ? 'border-primary/40 bg-primary/10 text-foreground font-semibold' : 'bg-muted/30 text-muted-foreground',
                    )}
                  >
                    <span className={cn('size-1.5 rounded-full', d.isBest ? 'bg-primary' : 'bg-muted-foreground')} />
                    <span>{d.trackId}</span>
                    <span>·</span>
                    <span>Best {formatTimestamp(d.seconds)}</span>
                    {d.firstSeen !== undefined && d.lastSeen !== undefined && (
                      <span className="text-[10px] opacity-75">
                        ({formatTimestamp(d.firstSeen)} → {formatTimestamp(d.lastSeen)})
                      </span>
                    )}
                  </button>
                ))}
              </div>
            )}
          </>
        )}
      </div>
    </section>
  )
}
