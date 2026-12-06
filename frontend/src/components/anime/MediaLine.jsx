import { AlertCircle, Bot, CheckCircle2, Hourglass, TriangleAlert, WandSparkles } from "lucide-react"
import { Progress } from "@/components/ui/progress"
import { now } from "@/api/client"
import { useT } from "@/i18n"
import { DecisionBadge } from "@/components/common"
import { formatAgo, formatEta } from "@/lib/format"
import { cn } from "@/lib/utils"

const CODEC = { h264: "H.264", hevc: "HEVC", av1: "AV1" }

/** "HEVC 10-bit", "H.264" */
export function videoLabel(video) {
  if (!video) return ""
  return `${CODEC[video.codec] || video.codec.toUpperCase()}${video.bitDepth === 10 ? " 10-bit" : ""}`
}

/** How the Traditional subtitles got onto the picture. */
export function howKey(subtitles) {
  if (subtitles.from === "burned_in") return "burned_in"
  if (subtitles.language === "zh-Hans") return "zhconvert"
  return subtitles.from === "file" ? "file" : "track"
}

/**
 * One line under an episode (or a collection file) saying what the phase 2 check found,
 * what the converter is doing now, or why it waits for you.
 */
export function MediaLine({ media, state, className }) {
  const { t } = useT()
  if (!media) return null

  if (state === "converting") {
    return (
      <div className={cn("mt-1 w-full max-w-72 space-y-1", className)} data-testid="media-converting">
        <p className="flex items-center gap-1.5 text-[11px] font-medium text-violet-800 dark:text-violet-200">
          <WandSparkles className="size-3 shrink-0" />
          {t(`media.step.${media.step || "encode"}`)}
        </p>
        <Progress value={(media.progress || 0) * 100} className="h-1.5 bg-violet-100 dark:bg-violet-950 [&>div]:bg-violet-500" />
        <p className="text-[11px] tabular-nums text-muted-foreground">
          {t("media.progress", { pct: Math.floor((media.progress || 0) * 100), fps: media.fps ?? "—", eta: formatEta(media.etaSeconds, t) })}
        </p>
      </div>
    )
  }

  if (state === "waiting_convert") {
    return media.error ? (
      <p className={cn("mt-1 flex items-start gap-1.5 text-[11px] text-red-600", className)}>
        <AlertCircle className="mt-px size-3 shrink-0" />
        <span>
          {t(`errors.${media.error.code}`, media.error.detail || {})}
          {media.nextRetryAt ? ` · ${t("queue.nextRetry", { ago: formatAgo(media.nextRetryAt, now(), t) })}` : ""}
        </span>
      </p>
    ) : (
      <p className={cn("mt-1 flex items-center gap-1.5 text-[11px] text-muted-foreground", className)}>
        <Hourglass className="size-3 shrink-0" />
        {t(`media.plan.${media.plan}`)}
      </p>
    )
  }

  if (state === "needs_review" && media.check?.ok === false) {
    // A collection episode that failed its check after converting: not in the library until you redo, re-pick or keep it.
    const c = media.check
    const reason = c.sync?.ok === false ? t("checks.syncBad", { s: c.sync.offset, pct: Math.round(c.sync.match * 100) }) : c.traditional?.ok === false ? t("checks.traditionalBad") : t("checks.pictureBad")
    return (
      <p className={cn("mt-1 flex items-start gap-1.5 text-[11px] font-medium text-amber-800 dark:text-amber-200", className)} data-testid="media-check-failed">
        <TriangleAlert className="mt-px size-3 shrink-0" />
        {t("checks.failed", { reason })}
      </p>
    )
  }

  if (state === "needs_review") {
    const s = media.subtitles
    return (
      <div className={cn("mt-1 space-y-1", className)} data-testid="media-review">
        <p className="flex flex-wrap items-center gap-1.5 text-[11px] font-medium text-amber-800 dark:text-amber-200">
          <TriangleAlert className="size-3 shrink-0" />
          {t(s.from === "burned_in" ? "media.simplifiedBurned" : "media.noSubs")}
          <DecisionBadge decidedBy={s.decidedBy} confidence={s.confidence} />
        </p>
        {s.note ? (
          <p className="flex max-w-md gap-1.5 rounded-md bg-violet-50 px-2 py-1 text-[11px] text-violet-900 dark:bg-violet-950 dark:text-violet-100">
            <Bot className="mt-px size-3 shrink-0" />
            {s.note}
          </p>
        ) : null}
      </div>
    )
  }

  if (state === "in_library" && media.done) {
    if (media.kept) {
      return (
        <p className={cn("mt-0.5 flex items-center gap-1.5 text-[11px] text-amber-700 dark:text-amber-300", className)}>
          <TriangleAlert className="size-3 shrink-0" />
          {t("media.kept")}
        </p>
      )
    }
    if (media.plan === "none") {
      return (
        <p className={cn("mt-0.5 flex items-center gap-1.5 text-[11px] text-emerald-700 dark:text-emerald-400", className)} data-testid="media-ok">
          <CheckCircle2 className="size-3 shrink-0" />
          {t(media.subtitles?.from === "track" ? "media.inside" : "media.ok", { video: videoLabel(media.video) })}
        </p>
      )
    }
    return (
      <p className={cn("mt-0.5 flex items-center gap-1.5 text-[11px] text-emerald-700 dark:text-emerald-400", className)} data-testid="media-converted">
        <WandSparkles className="size-3 shrink-0" />
        <span className="truncate">
          {t("media.convertedFrom", { from: videoLabel(media.video) })} · {t(`media.how.${howKey(media.subtitles)}`)}
        </span>
      </p>
    )
  }
  return null
}
