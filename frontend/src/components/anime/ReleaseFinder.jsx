import { useEffect, useState } from "react"
import {
  Bot, Check, ChevronDown, CircleHelp, Cpu, Info, Link2, ListOrdered, Loader2, Plus, RefreshCw, Search, Sparkles, X,
} from "lucide-react"
import { Badge } from "@/components/ui/badge"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import { findSeasonReleases, previewSeasonLink } from "@/api/client"
import { useT } from "@/i18n"
import { ErrorState, FilterText, Mono } from "@/components/common"
import { formatMonthDay, pad2 } from "@/lib/format"
import { cn } from "@/lib/utils"

const PIPELINE = ["keywords", "search", "parse", "check", "rank"]

/**
 * Finds a season's releases the way you do it by hand: short distinctive
 * keywords → dmhy → read every full title → check name, season, dates and
 * episode numbers → rank by your subgroup list. Code does all of it; the LLM
 * is asked only about candidates code is unsure of, and says so.
 *
 * value: { primary, backup, filter, offset }
 */
export function ReleaseFinder({ query, value, onChange, allowBackup = true }) {
  const { t, language } = useT()
  const [result, setResult] = useState(null)
  const [error, setError] = useState(null)
  const [loading, setLoading] = useState(true)
  const [step, setStep] = useState(0)
  const [keywords, setKeywords] = useState(null)
  const [newKeyword, setNewKeyword] = useState("")
  const [preview, setPreview] = useState(null)
  const [previewing, setPreviewing] = useState(false)
  const [showAllPreview, setShowAllPreview] = useState(false)

  const run = async (kws = keywords) => {
    setLoading(true)
    setError(null)
    setStep(0)
    const timer = setInterval(() => setStep((s) => Math.min(PIPELINE.length - 1, s + 1)), 260)
    try {
      const r = await findSeasonReleases({ ...query, keywords: kws })
      setResult(r)
      setKeywords(r.keywords.map((k) => k.text))
      const primary = r.candidates.find((c) => c.id === r.recommendedId) || null
      setPreview(null)
      onChange({ primary, backup: null, filter: primary?.filter ?? "", offset: r.offsetSuggested, subtitle: value?.subtitle })
    } catch (e) {
      setError(e)
    } finally {
      clearInterval(timer)
      setLoading(false)
    }
  }

  useEffect(() => {
    run(null)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [query.nameZh, query.seasonNumber])

  const selected = value?.primary
  const rows = preview || selected?.preview || []
  const visibleRows = showAllPreview ? rows : rows.slice(-5)

  const choose = (id) => {
    const c = result.candidates.find((x) => x.id === id)
    setPreview(null)
    onChange({ ...value, primary: c, backup: value.backup?.id === id ? null : value.backup, filter: c.filter })
  }

  const rerunPreview = async () => {
    setPreviewing(true)
    try {
      setPreview(await previewSeasonLink({ filter: value.filter, offset: Number(value.offset) || 0, sample: selected.preview }))
    } catch (e) {
      setPreview([])
      setError(e)
    } finally {
      setPreviewing(false)
    }
  }

  if (loading) {
    return (
      <div className="rounded-lg border bg-muted/30 p-5" data-testid="finder-loading">
        <p className="mb-3 flex items-center gap-2 text-sm font-medium">
          <Loader2 className="size-4 animate-spin" />
          {t("finder.searching", { name: query.nameZh })}
        </p>
        <ol className="space-y-1.5">
          {PIPELINE.map((p, i) => (
            <li key={p} className={cn("flex items-center gap-2 text-xs", i <= step ? "text-foreground" : "text-muted-foreground/60")}>
              {i < step ? <Check className="size-3.5 text-emerald-600" /> : i === step ? <Loader2 className="size-3.5 animate-spin" /> : <span className="size-3.5" />}
              <Cpu className="size-3 opacity-60" />
              {t(`finder.pipeline.${p}`)}
            </li>
          ))}
        </ol>
      </div>
    )
  }
  if (error && !result) return <ErrorState error={error} onRetry={() => run()} compact />
  if (!result) return null

  const notAired = result.aired === 0

  return (
    <div className="space-y-4">
      {/* keywords */}
      <div>
        <div className="mb-1.5 flex items-center gap-1.5 text-xs text-muted-foreground">
          <Search className="size-3.5" />
          {t("finder.keywords")}
          <span className="text-muted-foreground/70">· {t("finder.keywordsHint")}</span>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          {result.keywords.map((k) => (
            <span key={k.text} className="inline-flex items-center gap-1.5 rounded-full border bg-background py-0.5 pl-2.5 pr-1 text-xs">
              {k.text}
              <span className="rounded-full bg-muted px-1.5 tabular-nums text-muted-foreground">{k.hits}</span>
              <button
                className="rounded-full p-0.5 text-muted-foreground hover:bg-accent hover:text-foreground"
                aria-label={t("common.remove")}
                onClick={() => {
                  const next = keywords.filter((x) => x !== k.text)
                  if (next.length) run(next)
                }}
              >
                <X className="size-3" />
              </button>
            </span>
          ))}
          <form
            className="flex items-center gap-1"
            onSubmit={(e) => {
              e.preventDefault()
              if (!newKeyword.trim()) return
              run([...keywords, newKeyword.trim()])
              setNewKeyword("")
            }}
          >
            <Input value={newKeyword} onChange={(e) => setNewKeyword(e.target.value)} placeholder={t("finder.addKeyword")} className="h-7 w-32 text-xs" />
            <Button type="submit" size="icon-xs" variant="outline" aria-label={t("finder.addKeyword")}>
              <Plus />
            </Button>
          </form>
          <Button size="xs" variant="ghost" onClick={() => run()}>
            <RefreshCw />
            {t("finder.searchAgain")}
          </Button>
        </div>
      </div>

      {notAired ? (
        <div className="flex gap-3 rounded-lg border border-sky-200 bg-sky-50 p-4 text-sm text-sky-900 dark:border-sky-900 dark:bg-sky-950 dark:text-sky-100">
          <Info className="mt-0.5 size-4 shrink-0" />
          <div>
            <p className="font-medium">{t("finder.notAiredTitle")}</p>
            <p className="mt-1 text-sky-800 dark:text-sky-200">{t("finder.notAiredBody")}</p>
          </div>
        </div>
      ) : result.candidates.length === 0 ? (
        <div className="rounded-lg border border-dashed p-6 text-center text-sm text-muted-foreground">{t("finder.nothing")}</div>
      ) : (
        <>
          <div className="flex items-center justify-between">
            <p className="text-sm font-medium">{t("finder.candidates", { n: result.candidates.length })}</p>
            <p className="flex items-center gap-1 text-xs text-muted-foreground">
              <ListOrdered className="size-3.5" />
              {t("finder.rankedBy")}
            </p>
          </div>
          <RadioGroup value={selected?.id} onValueChange={choose} className="gap-2">
            {result.candidates.map((c) => (
              <CandidateCard
                key={c.id}
                c={c}
                selected={selected?.id === c.id}
                isBackup={value.backup?.id === c.id}
                recommended={c.id === result.recommendedId}
                allowBackup={allowBackup && selected?.id !== c.id}
                onToggleBackup={() => onChange({ ...value, backup: value.backup?.id === c.id ? null : c })}
                language={language}
              />
            ))}
          </RadioGroup>
          {result.rejected.length ? (
            <Collapsible>
              <CollapsibleTrigger className="group flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground">
                <ChevronDown className="size-3.5 transition-transform group-data-[state=open]:rotate-180" />
                {t("finder.rejected", { n: result.rejected.length })}
              </CollapsibleTrigger>
              <CollapsibleContent className="mt-2 space-y-1.5">
                {result.rejected.map((r) => (
                  <div key={r.id} className="flex items-start gap-2 rounded-md border border-dashed px-3 py-2 text-xs">
                    <X className="mt-0.5 size-3.5 shrink-0 text-red-500" />
                    <div className="min-w-0">
                      <p className="truncate font-mono text-muted-foreground line-through decoration-muted-foreground/40" title={r.titleSample}>{r.titleSample}</p>
                      <p className="mt-0.5 text-red-600 dark:text-red-400">{t(`finder.reject.${r.reason.code}`, { ...(r.reason.detail || {}), date: r.date })}</p>
                    </div>
                  </div>
                ))}
              </CollapsibleContent>
            </Collapsible>
          ) : null}
        </>
      )}

      {/* the link that will be created */}
      {selected ? (
        <div className="space-y-3 rounded-lg border bg-muted/30 p-4" data-testid="link-preview">
          <p className="flex items-center gap-1.5 text-sm font-medium">
            <Link2 className="size-4" />
            {t("finder.linkTitle")}
            <Badge variant="outline" className="ml-1">#1 · {selected.group.name}</Badge>
            {value.backup ? <Badge variant="outline">#2 · {value.backup.group.name}</Badge> : null}
          </p>
          <div className="grid gap-3 sm:grid-cols-[1fr_8rem]">
            <div className="space-y-1">
              <Label className="text-xs">{t("finder.url")}</Label>
              <Mono className="block">{selected.link.url}</Mono>
            </div>
            <div className="space-y-1">
              <Label htmlFor="offset" className="text-xs">{t("finder.offset")}</Label>
              <Input id="offset" type="number" value={value.offset} onChange={(e) => onChange({ ...value, offset: e.target.value })} className="h-8" />
            </div>
          </div>
          {result.offsetReason ? (
            <p className="-mt-1 text-xs text-muted-foreground">{t(`finder.offsetReason.${result.offsetReason.code}`, result.offsetReason.detail)}</p>
          ) : null}
          <div className="space-y-1">
            <Label htmlFor="filter" className="text-xs">{t("finder.filter")}</Label>
            <div className="flex gap-2">
              <Input id="filter" value={value.filter} onChange={(e) => onChange({ ...value, filter: e.target.value })} className="h-8 font-mono text-xs" />
              <Button variant="outline" size="sm" onClick={rerunPreview} disabled={previewing}>
                <RefreshCw className={cn(previewing && "animate-spin")} />
                {t("finder.rematch")}
              </Button>
            </div>
            <div className="rounded bg-background px-2 py-1"><FilterText value={value.filter} /></div>
          </div>
          {selected.subtitleSource === "track" ? (
            <div className="space-y-1.5 rounded-md border bg-background px-3 py-2.5" data-testid="subtitle-pick">
              <p className="text-sm font-medium">{t("finder.subtitle")}</p>
              <Select value={value.subtitle || "track:zh-Hant"} onValueChange={(v) => onChange({ ...value, subtitle: v })}>
                <SelectTrigger size="sm" className="h-8 w-full text-xs"><SelectValue /></SelectTrigger>
                <SelectContent>
                  {subtitleKinds(selected.subtitleLanguages, value.subtitle || "track:zh-Hant").map((k) => (
                    <SelectItem key={k} value={k} className="text-xs">{t(`episodes.subs.kind.${k}`)}</SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <p className="text-xs text-muted-foreground">{t("finder.subtitleHint")}</p>
            </div>
          ) : null}
          {rows.length ? (
            <div className="overflow-hidden rounded-md border bg-background">
              <div className="flex items-center justify-between border-b px-3 py-1.5 text-xs text-muted-foreground">
                <span>{t("finder.previewTitle", { matched: rows.filter((r) => r.matched).length, total: rows.length })}</span>
                {rows.length > 5 ? (
                  <button className="font-medium text-foreground hover:underline" onClick={() => setShowAllPreview((v) => !v)}>
                    {showAllPreview ? t("common.showLess") : t("common.showAll", { n: rows.length })}
                  </button>
                ) : null}
              </div>
              <ul className="divide-y text-xs">
                {visibleRows.map((r) => (
                  <li key={r.rssNumber + r.title} className="flex items-center gap-3 px-3 py-1.5">
                    {r.matched ? <Check className="size-3.5 shrink-0 text-emerald-600" /> : <X className="size-3.5 shrink-0 text-red-500" />}
                    <span className="min-w-0 flex-1 truncate font-mono" title={r.title}>{r.title}</span>
                    {r.repost ? <Badge variant="outline" className="h-5 text-[10px]">{t("finder.repost")}</Badge> : null}
                    <span className="shrink-0 tabular-nums text-muted-foreground">{formatMonthDay(r.pubDate, language)}</span>
                    <span className={cn("w-28 shrink-0 text-right font-medium tabular-nums", !r.matched && "text-muted-foreground")}>
                      {r.matched ? `RSS ${pad2(r.rssNumber)} → ${t("common.episodeN", { n: r.rssNumber - (Number(value.offset) || 0) })}` : t("finder.noMatch")}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  )
}

/** The subtitle choices: burn in each Chinese track the titles or the file name (every track when nothing names one), or keep
 * the file as downloaded; the current pick is always listed. */
export function subtitleKinds(languages = [], current) {
  const known = languages.length ? languages : ["zh-Hant", "zh-Hans"]
  return ["track:zh-Hant", "track:zh-Hans", "keep"].filter((k) => k === "keep" || k === current || known.includes(k.slice(6)))
}

/** "Simplified and Traditional", "Traditional" */
function subtitleLanguages(codes, t) {
  const names = (codes || []).map((c) => t(`finder.subs.lang.${c}`))
  return names.length === 2 ? t("finder.subs.and", { a: names[0], b: names[1] }) : names.join("")
}

function CheckChip({ state, label }) {
  const good = state === "ok" || state === "ok_simplified" || state === "ok_original"
  const unsure = state === "romaji_only"
  return (
    <span className={cn("inline-flex items-center gap-1", good ? "text-emerald-700 dark:text-emerald-400" : unsure ? "text-violet-700 dark:text-violet-300" : "text-red-600")}>
      {good ? <Check className="size-3" /> : unsure ? <CircleHelp className="size-3" /> : <X className="size-3" />}
      {label}
    </span>
  )
}

function CandidateCard({ c, selected, isBackup, recommended, allowBackup, onToggleBackup, language }) {
  const { t } = useT()
  const first = c.episodes[0]
  const last = c.episodes[c.episodes.length - 1]
  return (
    <label
      htmlFor={c.id}
      data-testid={`candidate-${c.id}`}
      className={cn(
        "flex min-w-0 cursor-pointer gap-3 rounded-lg border bg-background p-3 transition-colors hover:bg-accent/40",
        selected && "border-primary ring-1 ring-primary",
        isBackup && "border-dashed border-primary/60",
      )}
    >
      <RadioGroupItem value={c.id} id={c.id} className="mt-1" />
      <div className="min-w-0 flex-1 space-y-1.5">
        <div className="flex flex-wrap items-center gap-1.5">
          {c.group.priority ? (
            <span className="rounded bg-primary px-1.5 py-px text-[11px] font-semibold text-primary-foreground tabular-nums">{t("finder.priority", { n: c.group.priority })}</span>
          ) : (
            <span className="rounded border px-1.5 py-px text-[11px] text-muted-foreground">{t("finder.notInList")}</span>
          )}
          <span className="font-semibold">{c.group.name}</span>
          {c.group.source === "learned" ? (
            <span className="inline-flex items-center gap-0.5 text-[11px] text-emerald-700 dark:text-emerald-400">
              <Check className="size-3" />
              {t("subgroups.source.learned")}
            </span>
          ) : null}
          {recommended ? <Badge className="h-5 bg-emerald-600 text-[10px] text-white">{t("finder.recommended")}</Badge> : null}
          {isBackup ? <Badge variant="outline" className="h-5 text-[10px]">{t("finder.backup")}</Badge> : null}
          <span
            className={cn(
              "ml-auto inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium",
              c.decidedBy === "llm"
                ? "bg-violet-100 text-violet-800 dark:bg-violet-950 dark:text-violet-200"
                : c.decidedBy === "you"
                  ? "bg-amber-100 text-amber-900 dark:bg-amber-950 dark:text-amber-100"
                  : "bg-muted text-muted-foreground",
            )}
          >
            {c.decidedBy === "llm" ? <Sparkles className="size-3" /> : c.decidedBy === "you" ? <CircleHelp className="size-3" /> : <Cpu className="size-3" />}
            {c.decidedBy === "you" ? t("finder.byYou") : `${t(c.decidedBy === "llm" ? "finder.byLlm" : "finder.byCode")} ${Math.round(c.confidence * 100)}%`}
          </span>
        </div>
        <p className="truncate font-mono text-xs text-muted-foreground" title={c.titleSample}>{c.titleSample}</p>
        <div className="flex flex-wrap gap-x-3 gap-y-1 text-xs">
          <span className="font-medium tabular-nums">{t("finder.epRange", { from: pad2(first), to: pad2(last) })}</span>
          <span className="tabular-nums text-muted-foreground">{formatMonthDay(c.firstDate, language)} → {formatMonthDay(c.lastDate, language)}</span>
          <span className="text-muted-foreground">{c.resolution}</span>
          <span className={cn(c.subtitles.includes("繁") ? "text-foreground" : "text-muted-foreground")}>{c.subtitles}</span>
          <span className={cn("text-muted-foreground", c.codec !== "AVC" && "text-amber-700 dark:text-amber-400")}>{c.codec}</span>
        </div>
        <div className="flex flex-wrap gap-x-3 gap-y-1 text-[11px]">
          <CheckChip state={c.checks.name} label={t(`finder.check.name_${c.checks.name}`)} />
          <CheckChip state={c.checks.season} label={t("finder.check.season")} />
          <CheckChip state={c.checks.dates} label={t("finder.check.dates")} />
          <CheckChip state={c.checks.episodes} label={t("finder.check.episodes")} />
        </div>
        {c.subtitleSource ? (
          <p className="flex items-start gap-1.5 text-xs" data-testid="candidate-subtitles">
            <span
              className={cn(
                "inline-flex shrink-0 items-center gap-1 rounded-full px-1.5 py-px text-[10px] font-medium",
                c.subtitleReadBy === "llm" ? "bg-violet-100 text-violet-800 dark:bg-violet-950 dark:text-violet-200" : "bg-muted text-muted-foreground",
              )}
            >
              {c.subtitleReadBy === "llm" ? <Sparkles className="size-3" /> : <Cpu className="size-3" />}
              {t(c.subtitleReadBy === "llm" ? "finder.byLlm" : "finder.byCode")}
            </span>
            <span>{t(`finder.subs.${c.subtitleSource}`, { langs: subtitleLanguages(c.subtitleLanguages, t) })}</span>
          </p>
        ) : null}
        {c.subtitleNote ? (
          <p className="flex gap-1.5 rounded-md bg-violet-50 px-2 py-1.5 text-xs text-violet-900 dark:bg-violet-950 dark:text-violet-100">
            <Bot className="mt-px size-3.5 shrink-0" />
            {c.subtitleNote}
          </p>
        ) : null}
        {c.llmNote ? (
          <p className="flex gap-1.5 rounded-md bg-violet-50 px-2 py-1.5 text-xs text-violet-900 dark:bg-violet-950 dark:text-violet-100">
            <Bot className="mt-px size-3.5 shrink-0" />
            {c.llmNote}
          </p>
        ) : null}
        {c.decidedBy === "you" ? (
          <p className="rounded-md bg-amber-50 px-2 py-1.5 text-xs text-amber-900 dark:bg-amber-950 dark:text-amber-100">{t("finder.youNote")}</p>
        ) : null}
        {c.reposts.length ? (
          <p className="text-xs text-muted-foreground">{t("finder.repostNote", { ep: pad2(c.reposts[0].episode) })}</p>
        ) : null}
        {allowBackup ? (
          <button
            type="button"
            onClick={(e) => {
              e.preventDefault()
              onToggleBackup()
            }}
            className="text-xs font-medium text-muted-foreground underline-offset-2 hover:text-foreground hover:underline"
          >
            {isBackup ? t("finder.unsetBackup") : t("finder.setBackup")}
          </button>
        ) : null}
      </div>
    </label>
  )
}
