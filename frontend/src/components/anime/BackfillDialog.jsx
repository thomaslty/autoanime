import { useCallback, useEffect, useRef, useState } from "react"
import { Link, useNavigate } from "react-router"
import {
  AlertCircle, ArrowRight, Check, ChevronDown, CircleHelp, Cpu, FileUp, Loader2, MinusCircle, PackageOpen, RotateCcw, Search, Sparkles, X,
} from "lucide-react"
import { Button } from "@/components/ui/button"
import { Badge } from "@/components/ui/badge"
import { Input } from "@/components/ui/input"
import { Checkbox } from "@/components/ui/checkbox"
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { addCollection, findCollections, listCollections } from "@/api/client"
import { useT } from "@/i18n"
import { DecisionBadge, PosterArt } from "@/components/common"
import { formatBytes, formatDate } from "@/lib/format"
import { cn } from "@/lib/utils"

const STATE_CLS = {
  reading: "bg-blue-100 text-blue-800 dark:bg-blue-950 dark:text-blue-200",
  analysing: "bg-violet-100 text-violet-800 dark:bg-violet-950 dark:text-violet-200",
  ready: "bg-amber-100 text-amber-900 dark:bg-amber-950 dark:text-amber-100",
  downloading: "bg-blue-100 text-blue-800 dark:bg-blue-950 dark:text-blue-200",
  processing: "bg-violet-100 text-violet-800 dark:bg-violet-950 dark:text-violet-200",
  done: "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200",
  failed: "bg-red-100 text-red-700 dark:bg-red-950 dark:text-red-200",
}

export function CollectionStateBadge({ state, className }) {
  const { t } = useT()
  const busy = state === "reading" || state === "analysing"
  return (
    <span className={cn("inline-flex shrink-0 items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium whitespace-nowrap", STATE_CLS[state], className)}>
      {busy ? <Loader2 className="size-3 animate-spin" /> : null}
      {t(`collections.state.${state}`)}
    </span>
  )
}

/**
 * Backfill one season, opened from the show page's season tab. Code searches dmhy and reads every title ([01-24],
 * 合集, 全集, the 季度全集 category); the AI only checks what code can't tell. You pick a result, or paste your own
 * link or .torrent, which wins over the list. The season is always the one you opened it on.
 */
export function BackfillDialog({ show, season, open, onOpenChange }) {
  const { t, title, language } = useT()
  const navigate = useNavigate()
  const [steps, setSteps] = useState([])
  const [result, setResult] = useState(null)
  const [failed, setFailed] = useState(null)
  const [picked, setPicked] = useState(null)
  const [url, setUrl] = useState("")
  const [file, setFile] = useState(null)
  const [existing, setExisting] = useState(null)
  const [showSteps, setShowSteps] = useState(false)
  const [reading, setReading] = useState(false)
  const [error, setError] = useState(null)
  const [overrideAll, setOverrideAll] = useState(false)
  const fileRef = useRef(null)
  const run = useRef(0)

  const find = useCallback(async () => {
    const mine = ++run.current
    setSteps([])
    setResult(null)
    setFailed(null)
    try {
      const r = await findCollections(season.id, (s) => mine === run.current && setSteps(s))
      if (mine !== run.current) return
      setResult(r)
      setPicked((p) => (p === "own" ? p : r.candidates.find((c) => c.recommended)?.id ?? null))
    } catch (e) {
      if (mine === run.current) setFailed(e)
    }
  }, [show, season])

  useEffect(() => {
    if (!open) return undefined
    setUrl("")
    setFile(null)
    setPicked(null)
    setShowSteps(false)
    setError(null)
    setOverrideAll(false)
    setExisting(null)
    let live = true
    listCollections({ tmdbId: show.tmdbId, seasonNumber: season.number }).then((rows) => live && setExisting(rows)).catch(() => live && setExisting([]))
    find()
    return () => {
      live = false
      run.current += 1
    }
  }, [open, show, season, find])

  const searching = !result && !failed
  const recommended = result?.candidates.find((c) => c.recommended)?.id ?? null
  const chosen = result?.candidates.find((c) => c.id === picked)
  const ownReady = picked === "own" && (file || url.trim())
  const canRead = !reading && (ownReady || chosen)

  const setOwnUrl = (value) => {
    setUrl(value)
    setFile(null)
    setError(null)
    setPicked(value.trim() ? "own" : recommended)
  }
  const pickFile = (f) => {
    if (!f) return
    setFile(f)
    setUrl("")
    setError(null)
    setPicked("own")
  }
  const clearOwn = () => {
    setUrl("")
    setFile(null)
    setError(null)
    setPicked(recommended)
    if (fileRef.current) fileRef.current.value = ""
  }

  const read = async () => {
    setReading(true)
    setError(null)
    try {
      const base = { tmdbId: show.tmdbId, seasonNumber: season.number, overrideAllFiles: overrideAll }
      const body = picked === "own" ? (file ? { ...base, torrentFile: file } : { ...base, url: url.trim() }) : { ...base, url: chosen.pageUrl }
      const c = await addCollection(body)
      onOpenChange(false)
      navigate(`/collections/${c.id}`)
    } catch (e) {
      setError(e)
    } finally {
      setReading(false)
    }
  }

  if (!show || !season) return null
  const first = season.episodes[0]?.airDate
  const last = season.episodes[season.episodes.length - 1]?.airDate
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="flex max-h-[92vh] flex-col gap-0 overflow-hidden p-0 sm:max-w-2xl" data-testid="backfill-dialog">
        <DialogHeader className="border-b px-6 pt-6 pb-4">
          <DialogTitle>{t("backfill.seasonTitle", { n: season.number })}</DialogTitle>
          <DialogDescription>{t("backfill.seasonDesc")}</DialogDescription>
          <div className="mt-3 flex items-center gap-3 rounded-lg border bg-muted/40 p-2.5">
            <PosterArt hue={show.hue} src={show.posterUrl} title={title(show)} className="w-10 shrink-0 rounded" />
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-semibold">{title(show)}</p>
              <p className="truncate text-xs text-muted-foreground">
                {t("backfill.seasonLine", { n: season.number, count: season.episodes.length, from: formatDate(first, language), to: formatDate(last, language) })}
              </p>
            </div>
            <span className="shrink-0 text-xs tabular-nums text-muted-foreground">{t("backfill.owned", { owned: season.summary.owned, total: season.summary.total })}</span>
          </div>
        </DialogHeader>

        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-6 py-4">
          {existing?.length ? (
            <div className="space-y-1.5" data-testid="backfill-existing">
              <p className="text-xs font-medium text-muted-foreground">{t("backfill.alreadySeason", { n: season.number })}</p>
              {existing.map((c) => (
                <Link
                  key={c.id}
                  to={`/collections/${c.id}`}
                  onClick={() => onOpenChange(false)}
                  className="flex items-center gap-2 rounded-md border px-2.5 py-2 text-sm hover:bg-accent/50"
                  data-testid={`backfill-open-${c.id}`}
                >
                  <CollectionStateBadge state={c.state} />
                  <span className="min-w-0 flex-1 truncate font-mono text-[11px] text-muted-foreground" title={c.title}>{c.title}</span>
                  <span className="flex shrink-0 items-center gap-1 text-xs font-medium">{t("collections.open")}<ArrowRight className="size-3.5" /></span>
                </Link>
              ))}
            </div>
          ) : null}

          {searching || showSteps ? <SearchSteps steps={steps} /> : null}

          {failed ? (
            <Alert variant="destructive" className="animate-in fade-in" data-testid="backfill-search-failed">
              <AlertCircle />
              <AlertTitle>{t("backfill.searchFailed")}</AlertTitle>
              <AlertDescription className="flex flex-wrap items-center justify-between gap-2">
                <span>{t(`errors.${failed.code}`)}</span>
                <Button size="xs" variant="outline" onClick={find} data-testid="backfill-retry">
                  <RotateCcw />
                  {t("backfill.retry")}
                </Button>
              </AlertDescription>
            </Alert>
          ) : null}

          {result ? (
            <div className="space-y-3 animate-in fade-in slide-in-from-bottom-1 duration-300">
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
                <span className="inline-flex items-center gap-1.5">
                  <Search className="size-3.5" />
                  {t("backfill.summary", { searches: result.searches.length, titles: result.titles, found: result.candidates.length })}
                </span>
                <button type="button" className="font-medium text-foreground hover:underline" onClick={() => setShowSteps((v) => !v)} data-testid="backfill-how">
                  {showSteps ? t("backfill.hideSearch") : t("backfill.howItSearched")}
                </button>
              </div>

              {result.ai === "off" || result.ai === "no_answer" ? (
                <p className="flex items-start gap-2 rounded-md border border-dashed px-3 py-2 text-xs text-muted-foreground" data-testid="backfill-ai-note">
                  <Cpu className="mt-0.5 size-3.5 shrink-0" />
                  {t(result.ai === "off" ? "backfill.aiOff" : "backfill.aiNoAnswer")}
                </p>
              ) : null}

              {result.candidates.length ? (
                <RadioGroup value={picked === "own" ? "" : picked || ""} onValueChange={(v) => { setPicked(v); setError(null) }} className="gap-2">
                  {result.candidates.map((c) => (
                    <CandidateCard key={c.id} c={c} selected={picked === c.id} />
                  ))}
                </RadioGroup>
              ) : (
                <div className="flex flex-col items-center gap-1.5 rounded-lg border border-dashed px-4 py-8 text-center" data-testid="backfill-nothing">
                  <PackageOpen className="size-6 text-muted-foreground" />
                  <p className="text-sm font-medium">{t("backfill.nothing", { n: season.number })}</p>
                  <p className="text-xs text-muted-foreground">{t("backfill.nothingHint")}</p>
                </div>
              )}

              {result.left.length ? <LeftOut left={result.left} total={result.leftTotal} /> : null}
            </div>
          ) : null}
        </div>

        <div className="space-y-2 border-t px-6 py-3">
          <div
            className={cn(
              "space-y-2 rounded-lg border border-dashed p-3 transition-colors",
              picked === "own" && "border-solid border-primary ring-1 ring-primary",
            )}
            data-testid="backfill-own"
          >
            <div className="flex items-center justify-between gap-2">
              <p className="text-sm font-medium">{t("backfill.own")}</p>
              {picked === "own" ? (
                <Button size="xs" variant="ghost" onClick={clearOwn} data-testid="backfill-own-clear">
                  <X />
                  {t("backfill.clear")}
                </Button>
              ) : null}
            </div>
            <p className="text-xs text-muted-foreground">{t("backfill.ownHint")}</p>
            <div className="flex flex-col gap-2 sm:flex-row">
              <Input
                value={url}
                onChange={(e) => setOwnUrl(e.target.value)}
                placeholder={t("backfill.ownPlaceholder")}
                className="min-w-0 flex-1 font-mono text-xs"
                data-testid="backfill-url"
              />
              <Button variant="outline" onClick={() => fileRef.current?.click()} data-testid="backfill-torrent">
                <FileUp />
                {t("collections.chooseTorrent")}
              </Button>
              <input ref={fileRef} type="file" accept=".torrent" hidden onChange={(e) => pickFile(e.target.files?.[0])} data-testid="backfill-torrent-input" />
            </div>
            {file ? (
              <span className="inline-flex max-w-full items-center gap-1.5 rounded-md bg-muted px-2 py-1 font-mono text-[11px]">
                <FileUp className="size-3 shrink-0" />
                <span className="truncate">{file.name}</span>
              </span>
            ) : null}
          </div>

          {error ? (
            <Alert variant="destructive" className="animate-in fade-in" data-testid="backfill-read-error">
              <AlertCircle />
              <AlertDescription className="flex flex-wrap items-center justify-between gap-2">
                <span>{t(`errors.${error.code}`)}</span>
                {error.code === "collection_exists" ? (
                  <Link to={`/collections/${error.detail.id}`} onClick={() => onOpenChange(false)} className="inline-flex items-center gap-1 font-medium text-foreground hover:underline">
                    {t("backfill.openIt")}
                    <ArrowRight className="size-3.5" />
                  </Link>
                ) : null}
              </AlertDescription>
            </Alert>
          ) : null}
        </div>

        <DialogFooter className="items-center gap-3 border-t px-6 py-4 sm:justify-between">
          <div className="space-y-0.5">
            <label className="flex cursor-pointer items-center gap-2 text-sm font-medium" data-testid="backfill-override">
              <Checkbox checked={overrideAll} onCheckedChange={(v) => setOverrideAll(!!v)} />
              {t("backfill.overrideAll")}
            </label>
            {season.summary.owned ? (
              <p className="pl-6 text-xs text-muted-foreground">
                {t(overrideAll ? "backfill.overrideOn" : "backfill.overrideOff", { n: season.summary.owned })}
              </p>
            ) : null}
          </div>
          <div className="flex gap-2">
            <Button variant="outline" onClick={() => onOpenChange(false)}>{t("common.cancel")}</Button>
            <Button onClick={read} disabled={!canRead} data-testid="backfill-read">
              {reading ? <Loader2 className="animate-spin" /> : null}
              {t("collections.read")}
            </Button>
          </div>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function SearchSteps({ steps }) {
  const { t } = useT()
  const label = (s) => {
    if (s.id === "search") return s.searches?.length ? t("backfill.stepSearch", { n: s.searches.length, titles: s.searches.reduce((n, x) => n + x.hits, 0) }) : null
    if (s.id === "read") return s.state === "done" ? t("backfill.stepRead", { whole: s.whole }) : null
    if (s.state === "done") return t("backfill.stepAi", { n: s.count })
    if (s.state === "off") return t("backfill.stepAiOff", { n: s.count })
    if (s.state === "no_answer") return t("backfill.stepAiNoAnswer", { n: s.count })
    if (s.state === "skipped") return t("backfill.stepAiSkipped")
    return null
  }
  const list = steps.length ? steps : [{ id: "search", state: "running" }, { id: "read", state: "waiting" }, { id: "ai", state: "waiting" }]
  return (
    <ol className="space-y-2.5 rounded-lg border bg-muted/30 p-3 animate-in fade-in" data-testid="backfill-steps">
      {list.map((s) => (
        <li key={s.id} className={cn("flex gap-2.5 text-sm transition-opacity", s.state === "waiting" && "opacity-45")}>
          <StepIcon state={s.state} ai={s.id === "ai"} />
          <div className="min-w-0 flex-1">
            <p className="font-medium leading-5">{t(`backfill.step.${s.id}`)}</p>
            {label(s) ? <p className="text-xs text-muted-foreground">{label(s)}</p> : null}
            {s.id === "search" && s.searches?.length ? (
              <div className="mt-1.5 flex flex-wrap gap-1.5">
                {s.searches.map((x) => (
                  <span key={x.keyword + x.category} className="inline-flex items-center gap-1 rounded-md border bg-background px-1.5 py-0.5 text-[11px] animate-in fade-in zoom-in-95">
                    <span className="font-medium">{x.keyword}</span>
                    <span className="text-muted-foreground">· {t(`backfill.category.${x.category}`)}</span>
                    <span className="tabular-nums text-muted-foreground">{x.hits}</span>
                  </span>
                ))}
              </div>
            ) : null}
          </div>
        </li>
      ))}
    </ol>
  )
}

function StepIcon({ state, ai }) {
  const box = "mt-0.5 flex size-5 shrink-0 items-center justify-center rounded-full"
  if (state === "running") return <span className={cn(box, ai ? "bg-violet-100 text-violet-700" : "bg-blue-100 text-blue-700")}>{ai ? <Sparkles className="size-3 animate-pulse" /> : <Loader2 className="size-3 animate-spin" />}</span>
  if (state === "done") return <span className={cn(box, "bg-emerald-100 text-emerald-700")}><Check className="size-3" /></span>
  if (state === "failed") return <span className={cn(box, "bg-red-100 text-red-600")}><X className="size-3" /></span>
  if (state === "off" || state === "no_answer") return <span className={cn(box, "bg-amber-100 text-amber-800")}><CircleHelp className="size-3" /></span>
  if (state === "skipped") return <span className={cn(box, "bg-muted text-muted-foreground")}><MinusCircle className="size-3" /></span>
  return <span className={cn(box, "border border-dashed")} />
}

function Chip({ children, tone }) {
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-md border px-1.5 py-0.5 text-[11px] font-medium whitespace-nowrap",
        tone === "amber" ? "border-amber-300 bg-amber-50 text-amber-900 dark:bg-amber-950 dark:text-amber-100" : "bg-background",
      )}
    >
      {children}
    </span>
  )
}

function CandidateCard({ c, selected }) {
  const { t, language } = useT()
  const shifted = c.range[0] !== c.episodes[0]
  const note = c.note || (c.reason ? t(`backfill.reason.${c.reason.code}`, c.reason.detail) : null)
  return (
    <label
      htmlFor={c.id}
      className={cn(
        "flex min-w-0 cursor-pointer gap-3 rounded-lg border bg-background p-3 transition-colors hover:bg-accent/40",
        selected && "border-primary ring-1 ring-primary",
        c.decidedBy === "you" && !selected && "border-amber-300",
      )}
      data-testid={`backfill-candidate-${c.id}`}
    >
      <RadioGroupItem value={c.id} id={c.id} className="mt-1" />
      <div className="min-w-0 flex-1 space-y-1.5">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          {c.group.priority ? (
            <span className="rounded bg-primary px-1.5 py-px text-[11px] font-semibold text-primary-foreground tabular-nums">{t("finder.priority", { n: c.group.priority })}</span>
          ) : (
            <span className="rounded border px-1.5 py-px text-[11px] text-muted-foreground">{t("finder.notInList")}</span>
          )}
          <span className="text-sm font-semibold">{c.group.name}</span>
          {c.recommended ? <Badge className="h-5 bg-emerald-600 px-1.5 text-[10px] text-white">{t("backfill.recommended")}</Badge> : null}
          <DecisionBadge decidedBy={c.decidedBy} confidence={c.confidence} className="ml-auto" />
        </div>
        <p className="truncate font-mono text-[11px] text-muted-foreground" title={c.title}>{c.title}</p>
        <div className="flex flex-wrap items-center gap-1.5">
          <Chip>{shifted ? t("backfill.rangeShift", { from: c.range[0], to: c.range[1], a: c.episodes[0], b: c.episodes[1] }) : t("backfill.range", { from: c.range[0], to: c.range[1] })}</Chip>
          <Chip>{c.category}</Chip>
          <Chip>{c.resolution}</Chip>
          <Chip tone={c.burnedSimplified ? "amber" : null}>{c.burnedSimplified ? t("backfill.burnedSimplified") : c.subtitles}</Chip>
          <span className="text-[11px] tabular-nums text-muted-foreground">{formatBytes(c.sizeBytes)} · {formatDate(c.pubDate, language)}</span>
        </div>
        {note ? (
          <p
            className={cn(
              "flex items-start gap-1.5 text-xs",
              c.decidedBy === "llm" ? "text-violet-700 dark:text-violet-300" : c.decidedBy === "you" ? "text-amber-800 dark:text-amber-200" : "text-muted-foreground",
            )}
          >
            {c.decidedBy === "llm" ? <Sparkles className="mt-0.5 size-3 shrink-0" /> : c.decidedBy === "you" ? <CircleHelp className="mt-0.5 size-3 shrink-0" /> : <Cpu className="mt-0.5 size-3 shrink-0" />}
            <span>{note}</span>
          </p>
        ) : null}
      </div>
    </label>
  )
}

function LeftOut({ left, total }) {
  const { t, language } = useT()
  const [open, setOpen] = useState(false)
  return (
    <Collapsible open={open} onOpenChange={setOpen}>
      <CollapsibleTrigger className="flex items-center gap-1 text-xs font-medium text-muted-foreground hover:text-foreground" data-testid="backfill-left-out">
        <ChevronDown className={cn("size-3.5 transition-transform", open && "rotate-180")} />
        {t("backfill.leftOut", { n: total })}
      </CollapsibleTrigger>
      <CollapsibleContent>
        <ul className="mt-2 divide-y rounded-md border text-xs">
          {left.map((r) => (
            <li key={r.id} className="space-y-0.5 px-3 py-2">
              <div className="flex items-center gap-2">
                <span className="font-medium">{r.group}</span>
                <span className={cn("rounded px-1.5 py-0.5 text-[11px]", r.decidedBy === "llm" ? "bg-violet-100 text-violet-800 dark:bg-violet-950 dark:text-violet-200" : "bg-muted text-muted-foreground")}>
                  {t(`backfill.reason.${r.reason.code}`, r.reason.detail)}
                </span>
                <span className="ml-auto shrink-0 tabular-nums text-muted-foreground">{formatDate(r.pubDate, language)}</span>
              </div>
              <p className="truncate font-mono text-[11px] text-muted-foreground" title={r.title}>{r.title}</p>
              {r.note ? <p className="flex items-start gap-1.5 text-violet-700 dark:text-violet-300"><Sparkles className="mt-0.5 size-3 shrink-0" />{r.note}</p> : null}
            </li>
          ))}
        </ul>
      </CollapsibleContent>
    </Collapsible>
  )
}
