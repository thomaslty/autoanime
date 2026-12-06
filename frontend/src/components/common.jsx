import { createContext, useCallback, useContext, useState } from "react"
import {
  AlertCircle, ArrowDownToLine, Ban, CheckCircle2, CircleHelp, Clock, Cpu, Download, FolderInput, Hourglass, RefreshCw, ScanSearch, Search, Sparkles,
  Trash2, UserCheck, WandSparkles, X,
} from "lucide-react"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { useT } from "@/i18n"
import { cn } from "@/lib/utils"

/* ---------------- Poster art (mock posters: no image requests) ---------------- */

export function PosterArt({ hue = 220, title = "", src, className, children, square = false }) {
  const glyph = (title.replace(/^[【「[（(]/, "")[0] || "?").toUpperCase()
  const [failed, setFailed] = useState(false)
  return (
    <div
      className={cn("relative overflow-hidden bg-muted", square ? "aspect-square" : "aspect-[2/3]", className)}
      style={{
        backgroundImage: [
          `radial-gradient(120% 80% at 85% 10%, hsl(${(hue + 40) % 360} 85% 70% / 0.55), transparent 60%)`,
          `repeating-linear-gradient(135deg, hsl(0 0% 100% / 0.05) 0 2px, transparent 2px 9px)`,
          `linear-gradient(165deg, hsl(${hue} 55% 46%), hsl(${(hue + 30) % 360} 60% 20%))`,
        ].join(","),
      }}
    >
      <span className="pointer-events-none absolute -bottom-[8%] -right-[4%] select-none text-[7rem] font-black leading-none text-white/15">
        {glyph}
      </span>
      {src && !failed ? (
        <img src={src} alt="" loading="lazy" referrerPolicy="no-referrer" onError={() => setFailed(true)} className="absolute inset-0 size-full object-cover" />
      ) : null}
      {children}
    </div>
  )
}

/* ---------------- Weekday badge (the one strong colour on the wall) ---------------- */

const WEEKDAY_CLASS = {
  1: "bg-violet-600 text-white",
  2: "bg-orange-600 text-white",
  3: "bg-sky-500 text-white",
  4: "bg-teal-400 text-teal-950",
  5: "bg-yellow-400 text-yellow-950",
  6: "bg-amber-500 text-amber-950",
  7: "bg-rose-600 text-white",
}
export const weekdayClass = (d) => WEEKDAY_CLASS[d] || "bg-slate-700 text-white"

export function WeekdayBadge({ weekday, time, className }) {
  const { t } = useT()
  return (
    <div className={cn("flex w-11 flex-col items-center rounded-bl-[10px] py-1 shadow-md", weekdayClass(weekday), className)}>
      <span className="text-sm font-bold leading-none">{t(`weekday.short.${weekday}`)}</span>
      {time ? <span className="mt-0.5 text-[11px] font-semibold tabular-nums leading-none">{time}</span> : null}
    </div>
  )
}

/* ---------------- Episode state badge ---------------- */

const STATE_STYLE = {
  not_aired: { icon: Clock, cls: "border-border text-muted-foreground bg-transparent" },
  wanted: { icon: Search, cls: "border-amber-300 bg-amber-50 text-amber-800 dark:bg-amber-950 dark:text-amber-200" },
  available: { icon: Download, cls: "border-sky-300 bg-sky-50 text-sky-800 dark:bg-sky-950 dark:text-sky-200" },
  queued: { icon: Hourglass, cls: "border-border bg-secondary text-secondary-foreground" },
  downloading: { icon: ArrowDownToLine, cls: "border-blue-300 bg-blue-50 text-blue-800 dark:bg-blue-950 dark:text-blue-200" },
  importing: { icon: FolderInput, cls: "border-indigo-300 bg-indigo-50 text-indigo-800 dark:bg-indigo-950 dark:text-indigo-200" },
  in_library: { icon: CheckCircle2, cls: "border-emerald-300 bg-emerald-50 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200" },
  removed: { icon: Trash2, cls: "border-border bg-muted text-muted-foreground" },
  skipped: { icon: Ban, cls: "border-border bg-muted text-muted-foreground" },
  failed: { icon: AlertCircle, cls: "border-red-300 bg-red-50 text-red-700 dark:bg-red-950 dark:text-red-200" },
  unknown: { icon: CircleHelp, cls: "border-amber-300 bg-amber-50 text-amber-800 dark:bg-amber-950 dark:text-amber-200" },
  checking: { icon: ScanSearch, cls: "border-indigo-300 bg-indigo-50 text-indigo-800 dark:bg-indigo-950 dark:text-indigo-200" },
  waiting_convert: { icon: Hourglass, cls: "border-violet-200 bg-violet-50/60 text-violet-800 dark:bg-violet-950/60 dark:text-violet-200" },
  converting: { icon: WandSparkles, cls: "border-violet-300 bg-violet-50 text-violet-800 dark:bg-violet-950 dark:text-violet-200" },
  needs_review: { icon: CircleHelp, cls: "border-amber-300 bg-amber-50 text-amber-800 dark:bg-amber-950 dark:text-amber-200" },
}

export function EpisodeStateBadge({ state, progress }) {
  const { t } = useT()
  const s = STATE_STYLE[state] || STATE_STYLE.unknown
  const Icon = s.icon
  return (
    <span className={cn("inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-medium whitespace-nowrap", s.cls)}>
      <Icon className={cn("size-3", (state === "downloading" || state === "converting" || state === "checking") && "animate-pulse")} />
      {t(`episodeState.${state}`)}
      {(state === "downloading" || state === "converting") && progress != null ? <span className="tabular-nums">{Math.floor(progress * 100)}%</span> : null}
    </span>
  )
}

/* ---------------- Who decided: code, the AI, or you ---------------- */

/** decidedBy: code | llm | you — the same badge the release finder shows. */
/** Who made a call: code, the AI, or you. `confirmed` is a call you made yourself ("Your pick"), not one waiting for you. */
export function DecisionBadge({ decidedBy, confidence, confirmed, className }) {
  const { t } = useT()
  const yours = decidedBy === "you" && confirmed
  const Icon = decidedBy === "llm" ? Sparkles : yours ? UserCheck : decidedBy === "you" ? CircleHelp : Cpu
  return (
    <span
      className={cn(
        "inline-flex shrink-0 items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium whitespace-nowrap",
        decidedBy === "llm"
          ? "bg-violet-100 text-violet-800 dark:bg-violet-950 dark:text-violet-200"
          : yours
            ? "bg-sky-100 text-sky-800 dark:bg-sky-950 dark:text-sky-200"
            : decidedBy === "you"
            ? "bg-amber-100 text-amber-900 dark:bg-amber-950 dark:text-amber-100"
            : "bg-muted text-muted-foreground",
        className,
      )}
    >
      <Icon className="size-3" />
      {yours ? t("finder.yourPick") : decidedBy === "you" ? t("finder.byYou") : `${t(decidedBy === "llm" ? "finder.byLlm" : "finder.byCode")} ${Math.round(confidence * 100)}%`}
    </span>
  )
}

/** 繁化姬's terms: a program that uses its API says so, with a link to zhconvert.org. */
export function ZhconvertCredit({ className }) {
  const { t } = useT()
  return (
    <a href="https://zhconvert.org" target="_blank" rel="noreferrer" className={cn("underline-offset-2 hover:text-foreground hover:underline", className)} data-testid="zhconvert-credit">
      {t("mediaCfg.credit")} · zhconvert.org
    </a>
  )
}

/* ---------------- Page header ---------------- */

export function PageHeader({ title, description, actions, children }) {
  return (
    <div className="border-b bg-background/95 px-6 py-5 backdrop-blur supports-[backdrop-filter]:bg-background/80">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <h1 className="text-2xl font-bold tracking-tight">{title}</h1>
          {description ? <p className="mt-1 text-sm text-muted-foreground">{description}</p> : null}
        </div>
        {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
      </div>
      {children}
    </div>
  )
}

/* ---------------- Error / empty states ---------------- */

export function ErrorState({ error, onRetry, retrying, compact = false }) {
  const { t } = useT()
  return (
    <div className={cn("flex flex-col items-center justify-center gap-3 text-center", compact ? "py-6" : "py-20")}>
      <div className="flex size-11 items-center justify-center rounded-full bg-red-50 text-red-600 dark:bg-red-950">
        <AlertCircle className="size-5" />
      </div>
      <div>
        <p className="font-medium">{t(`errors.${error?.code || "unknown"}`, error?.detail || {})}</p>
        <p className="mt-1 text-sm text-muted-foreground">{t("errors.hint")}</p>
      </div>
      {onRetry ? (
        <Button variant="outline" size="sm" onClick={onRetry} disabled={retrying}>
          <RefreshCw className={cn(retrying && "animate-spin")} />
          {t("common.retry")}
        </Button>
      ) : null}
    </div>
  )
}

export function EmptyState({ icon: Icon, title, description, children }) {
  return (
    <div className="flex flex-col items-center justify-center gap-3 py-20 text-center">
      {Icon ? (
        <div className="flex size-14 items-center justify-center rounded-2xl bg-muted text-muted-foreground">
          <Icon className="size-6" />
        </div>
      ) : null}
      <div className="max-w-sm">
        <p className="text-lg font-semibold">{title}</p>
        {description ? <p className="mt-1 text-sm text-muted-foreground">{description}</p> : null}
      </div>
      {children ? <div className="mt-2 flex flex-wrap justify-center gap-2">{children}</div> : null}
    </div>
  )
}

export function GridSkeleton({ count = 12, className, item = "aspect-[3/4]" }) {
  return (
    <div className={className}>
      {Array.from({ length: count }).map((_, i) => (
        <Skeleton key={i} className={cn("w-full rounded-md", item)} />
      ))}
    </div>
  )
}

/* ---------------- Toasts ---------------- */

const ToastContext = createContext(null)

export function ToastProvider({ children }) {
  const [toasts, setToasts] = useState([])
  const dismiss = useCallback((id) => setToasts((list) => list.filter((x) => x.id !== id)), [])
  const toast = useCallback(
    (opts) => {
      const id = Math.random().toString(36).slice(2)
      setToasts((list) => [...list.slice(-3), { id, variant: "default", ...opts }])
      setTimeout(() => dismiss(id), opts.duration ?? 4500)
      return id
    },
    [dismiss],
  )
  return (
    <ToastContext.Provider value={toast}>
      {children}
      <div className="pointer-events-none fixed bottom-4 right-4 z-[100] flex w-[22rem] max-w-[calc(100vw-2rem)] flex-col gap-2">
        {toasts.map((x) => (
          <div
            key={x.id}
            role="status"
            className={cn(
              "pointer-events-auto flex items-start gap-3 rounded-lg border bg-popover p-3.5 text-sm shadow-lg animate-in fade-in slide-in-from-bottom-3",
              x.variant === "error" && "border-red-200 bg-red-50 text-red-900 dark:border-red-900 dark:bg-red-950 dark:text-red-100",
              x.variant === "success" && "border-emerald-200 dark:border-emerald-900",
            )}
          >
            {x.variant === "error" ? <AlertCircle className="mt-0.5 size-4 shrink-0 text-red-600" /> : null}
            {x.variant === "success" ? <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-emerald-600" /> : null}
            <div className="min-w-0 flex-1">
              <p className="font-medium leading-snug">{x.title}</p>
              {x.description ? <p className="mt-0.5 text-xs opacity-80">{x.description}</p> : null}
              {x.action ? (
                <button className="mt-2 text-xs font-semibold underline underline-offset-2" onClick={() => { x.action.onClick(); dismiss(x.id) }}>
                  {x.action.label}
                </button>
              ) : null}
            </div>
            <button className="opacity-50 hover:opacity-100" onClick={() => dismiss(x.id)} aria-label="close">
              <X className="size-4" />
            </button>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  )
}

export function useToast() {
  return useContext(ToastContext)
}

/* ---------------- Small bits ---------------- */

export function Mono({ children, className }) {
  return <code className={cn("rounded bg-muted px-1.5 py-0.5 font-mono text-[12px] break-all", className)}>{children}</code>
}

/** Highlights `:ep:` and `:*:` inside a filter. */
export function FilterText({ value, className }) {
  const parts = value.split(/(:ep:|:\*:)/g)
  return (
    <code className={cn("font-mono text-[12px] leading-relaxed break-all", className)}>
      {parts.map((p, i) =>
        p === ":ep:" ? (
          <span key={i} className="rounded bg-blue-100 px-1 font-semibold text-blue-700 dark:bg-blue-950 dark:text-blue-300">:ep:</span>
        ) : p === ":*:" ? (
          <span key={i} className="rounded bg-violet-100 px-1 font-semibold text-violet-700 dark:bg-violet-950 dark:text-violet-300">:*:</span>
        ) : (
          <span key={i}>{p}</span>
        ),
      )}
    </code>
  )
}

export function StatusDot({ ok, warn, loading }) {
  if (loading) {
    return <span className="relative flex size-2.5"><span className="relative inline-flex size-2.5 rounded-full bg-muted-foreground/30" /></span>
  }
  return (
    <span className="relative flex size-2.5">
      {!ok ? <span className={cn("absolute inline-flex h-full w-full animate-ping rounded-full opacity-60", warn ? "bg-amber-400" : "bg-red-400")} /> : null}
      <span className={cn("relative inline-flex size-2.5 rounded-full", ok ? "bg-emerald-500" : warn ? "bg-amber-500" : "bg-red-500")} />
    </span>
  )
}

/** TheTVDB's terms: attribution with a direct link to TheTVDB.com wherever its data is shown. */
export function TvdbAttribution({ short = false, className }) {
  const { t } = useT()
  return (
    <a
      href="https://thetvdb.com/subscribe"
      target="_blank"
      rel="noreferrer"
      className={cn("underline-offset-2 hover:text-foreground hover:underline", className)}
      data-testid="tvdb-attribution"
    >
      {t(short ? "wall.tvdbShort" : "wall.tvdb")}
    </a>
  )
}
