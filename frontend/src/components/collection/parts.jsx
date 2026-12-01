import { AlertCircle, Bot, Check, CheckCircle2, CircleSlash, Loader2, RotateCcw, Sparkles, Undo2, WandSparkles, XCircle } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Checkbox } from "@/components/ui/checkbox"
import { Progress } from "@/components/ui/progress"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { useT } from "@/i18n"
import { DecisionBadge } from "@/components/common"
import { MediaLine } from "@/components/anime/MediaLine"
import { cn } from "@/lib/utils"

export const ACTION_CLS = {
  convert: "bg-violet-100 text-violet-800 dark:bg-violet-950 dark:text-violet-200",
  convert_zh: "bg-violet-100 text-violet-800 dark:bg-violet-950 dark:text-violet-200",
  transcode: "bg-violet-100 text-violet-800 dark:bg-violet-950 dark:text-violet-200",
  rename: "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200",
  skip_have: "bg-muted text-muted-foreground",
  skip: "bg-muted text-muted-foreground",
  hold: "bg-amber-100 text-amber-900 dark:bg-amber-950 dark:text-amber-100",
  pick: "bg-amber-100 text-amber-900 dark:bg-amber-950 dark:text-amber-100",
}

export const FILE_STATE_CLS = {
  planned: "text-muted-foreground",
  waiting: "text-muted-foreground",
  downloading: "text-blue-700 dark:text-blue-300",
  checking: "text-indigo-700 dark:text-indigo-300",
  waiting_convert: "text-violet-700 dark:text-violet-300",
  converting: "text-violet-700 dark:text-violet-300",
  check_failed: "text-amber-700 dark:text-amber-300",
  importing: "text-indigo-700 dark:text-indigo-300",
  in_library: "text-emerald-700 dark:text-emerald-400",
  failed: "text-red-600",
  skipped: "text-muted-foreground",
}

const LANG_CLS = {
  "zh-Hant": "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200",
  "zh-Hans": "bg-violet-100 text-violet-800 dark:bg-violet-950 dark:text-violet-200",
  unknown: "bg-muted text-muted-foreground",
}

/** "track:zh-Hant", "file:zh-Hans", "picture": a quick setting names a kind of subtitle, so a file with its tracks in another order still gets the right one. */
export const kindOf = (o) => (o.from === "burned_in" ? "picture" : `${o.from}:${o.language}`)

export const isOff = (f) => f.action === "skip" || f.action === "skip_have"

export function optionLabel(t, o) {
  return o ? (o.from === "burned_in" ? t("collections.subs.picture") : o.label) : "—"
}

/** What a file would use if it followed the quick setting (or the suggestion). */
export function followTarget(c, f) {
  if (c.quick.subtitle === "suggested") return f.options.find((o) => o.id === f.suggested.id)
  return f.options.find((o) => kindOf(o) === c.quick.subtitle) || null
}

export function LangTag({ language, className }) {
  const { t } = useT()
  const lang = language || "unknown"
  return <span className={cn("shrink-0 rounded-full px-1.5 py-px text-[11px] font-medium whitespace-nowrap", LANG_CLS[lang], className)}>{t(`collections.subs.lang.${lang}`)}</span>
}

export function ActionChip({ action }) {
  const { t } = useT()
  return <span className={cn("inline-flex rounded-full px-2 py-0.5 text-[11px] font-medium whitespace-nowrap", ACTION_CLS[action])}>{t(`collections.action.${action}`)}</span>
}

/** A short "who decided" line for one file's subtitle: suggested by the AI/code, set by the quick setting, or yours. */
export function PickBadge({ pick }) {
  const { t } = useT()
  if (pick.source === "quick") {
    return <span className="inline-flex items-center gap-1 rounded-full bg-muted px-2 py-0.5 text-[11px] font-medium whitespace-nowrap text-muted-foreground">{t("collections.pickFrom.quick")}</span>
  }
  return <DecisionBadge decidedBy={pick.decidedBy} confidence={pick.confidence} confirmed={pick.confirmed} />
}

/* ---------------- Quick settings: once for every episode ---------------- */

export function QuickSettings({ c, busy, anyHave, onQuick, onReplace, className }) {
  const { t } = useT()
  const ready = c.state === "ready"
  const total = c.files.filter((f) => !f.skip).length
  const chosen = c.quickOptions.find((o) => o.kind === c.quick.subtitle)
  const missing = chosen ? total - chosen.files : 0
  const ai = c.aiReadsFolders
  return (
    <Card className={cn("gap-3 py-5", className)} data-testid="quick-settings">
      <CardHeader className="px-5">
        <CardTitle className="text-base">{t("collections.quick.title")}</CardTitle>
        <CardDescription>{t("collections.quick.desc")}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-3 px-5">
        <div className="grid gap-1.5 sm:grid-cols-[7rem_minmax(0,1fr)] sm:items-center">
          <p className="text-sm text-muted-foreground">{t("collections.subtitles")}</p>
          <Select value={c.quick.subtitle} onValueChange={onQuick} disabled={!ready || busy === "quick"}>
            <SelectTrigger className="h-9 w-full" data-testid="quick-subtitle"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="suggested">{t("collections.quickKind.suggested")}</SelectItem>
              {c.quickOptions.map((o) => (
                <SelectItem key={o.kind} value={o.kind}>
                  {t(`collections.quickKind.${o.kind}`)}
                  <span className="text-xs text-muted-foreground">{t("collections.quick.filesHave", { n: o.files, total })}</span>
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <p className="text-sm text-muted-foreground">{t("collections.audio")}</p>
          <p className="text-sm">{c.audio ? t("collections.quick.audioOne", { codec: c.audio.toUpperCase() }) : t("collections.readAfterDownload")}</p>
        </div>
        {missing > 0 ? (
          <p className="flex items-start gap-1.5 text-xs text-amber-800 dark:text-amber-200">
            <AlertCircle className="mt-px size-3.5 shrink-0" />
            {t("collections.quick.missing", { n: missing })}
          </p>
        ) : null}
        {ready && anyHave ? (
          <label className="flex cursor-pointer items-start gap-2 text-sm">
            <Checkbox checked={c.replaceExisting} onCheckedChange={(v) => onReplace(!!v)} disabled={busy === "replace"} className="mt-0.5" data-testid="replace-existing" />
            <span>
              {t("collections.replaceExisting")}
              <span className="block text-xs text-muted-foreground">{t("collections.replaceHint")}</span>
            </span>
          </label>
        ) : null}
        <p className="rounded-md bg-muted/60 px-2.5 py-1.5 text-xs text-muted-foreground">
          <CheckCircle2 className="mr-1 inline size-3.5 align-[-3px]" />
          {t(ai ? "collections.quick.checks" : "collections.quick.checksNoAi")}
        </p>
      </CardContent>
    </Card>
  )
}

/* ---------------- What the AI (or code) suggests ---------------- */

export function SuggestionCard({ c, busy, onUse, className }) {
  const { t } = useT()
  const s = c.suggestion
  const ready = c.state === "ready"
  const overrides = c.files.filter((f) => f.override).length
  const inUse = c.quick.subtitle === "suggested" && !overrides
  const total = c.files.filter((f) => !f.skip).length
  return (
    <Card className={cn("gap-3 py-5", s.needsYou && "border-amber-300 dark:border-amber-800", className)} data-testid="suggestion">
      <CardHeader className="px-5">
        <CardTitle className="flex items-center gap-1.5 text-base">
          {s.decidedBy === "llm" ? <Sparkles className="size-4 text-violet-600" /> : <Bot className="size-4 text-muted-foreground" />}
          {t(s.decidedBy === "llm" ? "collections.suggest.titleAi" : "collections.suggest.titleCode")}
        </CardTitle>
        <CardAction><DecisionBadge decidedBy={s.decidedBy} confidence={s.confidence} /></CardAction>
      </CardHeader>
      <CardContent className="space-y-2.5 px-5">
        {s.kind ? (
          <p className="text-sm">
            {t("collections.suggest.main", { kind: t(`collections.quickKind.${s.kind}`), n: total - s.differs.length, total })}
          </p>
        ) : null}
        {s.differs.length ? (
          <ul className="space-y-1.5">
            {s.differs.map((d) => (
              <li key={d.fileId} className="rounded-md bg-violet-50 px-2.5 py-1.5 text-xs text-violet-900 dark:bg-violet-950 dark:text-violet-100">
                <span className="font-medium">{t("collections.suggest.ep", { n: d.episode, label: d.label })}</span>
                {d.note ? <span className="block">{d.note}</span> : null}
              </li>
            ))}
          </ul>
        ) : null}
        {s.needsYou ? (
          <p className="flex items-start gap-1.5 text-xs text-amber-800 dark:text-amber-200">
            <AlertCircle className="mt-px size-3.5 shrink-0" />
            {t("collections.suggest.needsYou", { n: s.needsYou })}
          </p>
        ) : null}
        {ready ? (
          <div className="flex flex-wrap items-center gap-2 pt-1">
            <Button size="sm" variant={inUse ? "outline" : "default"} disabled={inUse || busy === "suggestion"} onClick={onUse} data-testid="use-suggestion">
              {busy === "suggestion" ? <Loader2 className="animate-spin" /> : inUse ? <Check /> : <Undo2 />}
              {t(inUse ? "collections.suggest.inUse" : "collections.suggest.use")}
            </Button>
            {!inUse ? <span className="text-xs text-muted-foreground">{t("collections.suggest.useHint", { n: overrides })}</span> : null}
          </div>
        ) : null}
      </CardContent>
    </Card>
  )
}

/* ---------------- One episode's subtitle ---------------- */

/** A dropdown: follow the quick setting (shows what that resolves to), or this file's own tracks and files. */
export function SubtitleSelect({ c, f, busy, onPick }) {
  const { t } = useT()
  const target = followTarget(c, f)
  const ready = c.state === "ready"
  return (
    <Select value={f.override ?? "__follow"} onValueChange={(v) => onPick(v === "__follow" ? null : v)} disabled={!ready || busy === `sub-${f.id}`}>
      <SelectTrigger size="sm" className={cn("h-7 w-full text-xs", f.override && "border-sky-400 dark:border-sky-700", !f.pick.confirmed && "border-amber-400")} data-testid={`sub-select-${f.id}`}>
        <SelectValue />
      </SelectTrigger>
      <SelectContent className="max-h-80">
        <SelectItem value="__follow" className="text-xs">
          <span className="text-muted-foreground">{t(c.quick.subtitle === "suggested" ? "collections.follow.suggested" : "collections.follow.quick")}</span>
          {target ? optionLabel(t, target) : t("collections.follow.none")}
        </SelectItem>
        {f.options.map((o) => (
          <SelectItem key={o.id} value={o.id} className="text-xs">
            {optionLabel(t, o)}
            {o.from !== "burned_in" || o.language ? <LangTag language={o.language} /> : null}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}

/* ---------------- The check after converting ---------------- */

/** Traditional (code reads the text) · in sync with the speech (code) · the picture (AI). */
export function CheckList({ check, compact, className }) {
  const { t } = useT()
  if (!check) return null
  const rows = [
    ["traditional", check.traditional, check.traditional.ok ? t(check.traditional.converted ? "checks.traditionalOkZh" : "checks.traditionalOk") : t("checks.traditionalBad")],
    ["sync", check.sync, check.sync.ok
      ? t("checks.syncOk", { pct: Math.round(check.sync.match * 100) })
      : t("checks.syncBad", { s: check.sync.offset, pct: Math.round(check.sync.match * 100) })],
    ["picture", check.picture, check.picture.ok ? t("checks.pictureOk") : check.picture.ok === false ? t("checks.pictureBad") : t("checks.noAnswer")],
  ].filter(([, r]) => r && r.skipped !== "rename")
  // ok null without a skip reason: the AI was asked but did not answer, so it is shown like a skipped check
  const off = (r) => r.skipped || r.ok == null
  if (compact) {
    return (
      <p className={cn("flex flex-wrap gap-x-2 gap-y-0.5 text-[11px]", className)} data-testid="check-compact">
        {rows.map(([k, r]) => (
          <span key={k} className={cn("inline-flex items-center gap-0.5", off(r) ? "text-muted-foreground" : r.ok ? "text-emerald-700 dark:text-emerald-400" : "font-medium text-amber-700 dark:text-amber-300")}>
            {off(r) ? <CircleSlash className="size-3" /> : r.ok ? <Check className="size-3" /> : <XCircle className="size-3" />}
            {t(`checks.short.${k}`)}
          </span>
        ))}
      </p>
    )
  }
  return (
    <ul className={cn("space-y-1 text-xs", className)} data-testid="check-list">
      {rows.map(([k, r, text]) => (
        <li key={k} className={cn("flex items-start gap-1.5", off(r) ? "text-muted-foreground" : r.ok ? "text-emerald-800 dark:text-emerald-300" : "font-medium text-amber-800 dark:text-amber-200")}>
          {off(r) ? <CircleSlash className="mt-px size-3.5 shrink-0" /> : r.ok ? <CheckCircle2 className="mt-px size-3.5 shrink-0" /> : <XCircle className="mt-px size-3.5 shrink-0" />}
          <span className="min-w-0">
            <span className="font-medium">{t(`checks.name.${k}`)}</span>
            {" · "}
            {r.skipped === "ai_off" ? t("checks.pictureSkipped") : text}
            <span className="ml-1 text-muted-foreground">{t(`checks.by.${r.by || "code"}`)}</span>
          </span>
        </li>
      ))}
    </ul>
  )
}

/** A failed check: use the subtitle that matches, convert again, pick another, or keep it as it is. */
export function FixActions({ f, busy, onRepick, onRedo, onKeep, className }) {
  const { t } = useT()
  const better = f.check?.better
  const others = f.options.filter((o) => o.id !== f.pick.id && o.from !== "burned_in")
  return (
    <div className={cn("space-y-1.5", className)} data-testid="fix-actions">
      <div className="flex flex-wrap gap-1.5">
        {better ? (
          <Button size="xs" onClick={() => onRepick(better.id)} disabled={busy === `fix-${f.id}`} data-testid="fix-better">
            <WandSparkles />
            {t("checks.useBetter", { label: better.label, pct: Math.round(better.match * 100) })}
          </Button>
        ) : null}
        <Button size="xs" variant="outline" onClick={onRedo} disabled={busy === `fix-${f.id}`} data-testid="fix-redo">
          <RotateCcw />
          {t("checks.redo")}
        </Button>
        <Button size="xs" variant="ghost" onClick={onKeep} disabled={busy === `fix-${f.id}`} data-testid="fix-keep">
          {t("checks.keep")}
        </Button>
      </div>
      {others.length ? (
        <Select value="" onValueChange={onRepick}>
          <SelectTrigger size="sm" className="h-7 w-56 text-xs" data-testid="fix-pick"><SelectValue placeholder={t("checks.pickOther")} /></SelectTrigger>
          <SelectContent>
            {others.map((o) => (
              <SelectItem key={o.id} value={o.id} className="text-xs">{o.label}<LangTag language={o.language} /></SelectItem>
            ))}
          </SelectContent>
        </Select>
      ) : null}
    </div>
  )
}

/** One file's progress once started: download, convert, the check, the library. */
export function FileProgress({ f, busy, onRetry, onRepick, onKeep, compact }) {
  const { t } = useT()
  if (f.state === "skipped") return <span className="text-xs text-muted-foreground">—</span>
  const media = { step: f.step, progress: f.convertProgress, fps: f.fps, etaSeconds: f.etaSeconds, error: f.error, nextRetryAt: f.nextRetryAt, plan: f.action === "convert_zh" ? "convert_burn_in" : f.action === "transcode" ? "transcode" : "burn_in" }
  return (
    <div className="space-y-1" data-testid="cfile-progress">
      <p className={cn("flex items-center gap-1.5 text-xs font-medium", FILE_STATE_CLS[f.state])}>
        {f.state === "in_library" ? <CheckCircle2 className="size-3.5" /> : f.state === "failed" || f.state === "check_failed" ? <XCircle className="size-3.5" /> : ["downloading", "checking", "converting", "importing"].includes(f.state) ? <Loader2 className="size-3.5 animate-spin" /> : null}
        {t(`collections.fileState.${f.state}`)}
        {f.state === "downloading" ? <span className="tabular-nums">{Math.floor(f.progress * 100)}%</span> : null}
        {f.kept ? <span className="font-normal text-amber-700 dark:text-amber-300">· {t("checks.kept")}</span> : null}
      </p>
      {f.state === "downloading" ? <Progress value={f.progress * 100} className="h-1.5 w-40" /> : null}
      {f.state === "converting" || (f.state === "waiting_convert" && f.error) ? <MediaLine media={media} state={f.state} className="mt-0" /> : null}
      {f.check && (f.state === "in_library" || f.state === "check_failed") ? <CheckList check={f.check} compact={compact || f.state === "in_library"} /> : null}
      {f.state === "check_failed" ? (
        <FixActions f={f} busy={busy} onRepick={onRepick} onRedo={onRetry} onKeep={onKeep} />
      ) : null}
      {f.state === "failed" && f.error ? (
        <div className="space-y-1">
          <p className="text-[11px] text-red-600">{t(`errors.${f.error.code}`, f.error.detail || {})}</p>
          <Button size="xs" variant="outline" onClick={onRetry} disabled={busy === `fix-${f.id}`} data-testid="cfile-retry">
            <RotateCcw className={cn(busy === `fix-${f.id}` && "animate-spin")} />
            {t("common.retry")}
          </Button>
        </div>
      ) : null}
    </div>
  )
}

/** Filters over the episode list: all, the ones you changed, the ones waiting for you, failed checks. */
export function useEpisodeFilters(c) {
  const ready = c.state === "ready"
  const groups = {
    all: c.files,
    changed: c.files.filter((f) => f.override || f.confirmed),
    needsYou: c.files.filter((f) => (ready && (!f.pick.confirmed || f.conflict)) || f.state === "check_failed" || f.state === "failed"),
  }
  return groups
}

export function FilterTabs({ groups, value, onChange }) {
  const { t } = useT()
  return (
    <div className="inline-flex rounded-lg bg-muted p-0.5 text-xs" role="tablist">
      {Object.entries(groups).map(([k, list]) => (
        <button
          key={k}
          role="tab"
          aria-selected={value === k}
          onClick={() => onChange(k)}
          className={cn("rounded-md px-2.5 py-1 font-medium text-muted-foreground transition-colors", value === k && "bg-background text-foreground shadow-sm", k === "needsYou" && list.length && "text-amber-800 dark:text-amber-200")}
          data-testid={`filter-${k}`}
        >
          {t(`collections.filter.${k}`)} <span className="tabular-nums opacity-70">{list.length}</span>
        </button>
      ))}
    </div>
  )
}
