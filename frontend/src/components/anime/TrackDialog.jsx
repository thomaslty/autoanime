import { useEffect, useMemo, useState } from "react"
import { useNavigate } from "react-router"
import { AlertTriangle, Check, Hand, Loader2, Zap } from "lucide-react"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Button } from "@/components/ui/button"
import { Badge } from "@/components/ui/badge"
import { Checkbox } from "@/components/ui/checkbox"
import { Label } from "@/components/ui/label"
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { addSeasonLink, matchScheduleEntry, trackAnime } from "@/api/client"
import { useT } from "@/i18n"
import { ErrorState, PosterArt, useToast } from "@/components/common"
import { ReleaseFinder } from "./ReleaseFinder"
import { formatDate } from "@/lib/format"
import { cn } from "@/lib/utils"

const STEPS = ["match", "releases", "mode"]

/**
 * Track an anime season. From the wall (`entry`, a Bangumi row → TMDB match)
 * or from search (`tmdb`, already a TMDB show).
 */
export function TrackDialog({ entry, tmdb, initialSeason, open, onOpenChange, onTracked }) {
  const { t, language, title } = useT()
  const toast = useToast()
  const navigate = useNavigate()
  const [step, setStep] = useState(0)
  const [match, setMatch] = useState(null)
  const [matchError, setMatchError] = useState(null)
  const [matching, setMatching] = useState(false)
  const [candidateId, setCandidateId] = useState(null)
  const [seasonNumber, setSeasonNumber] = useState(1)
  const [finder, setFinder] = useState({ primary: null, backup: null, filter: "", offset: 0 })
  const [mode, setMode] = useState("auto")
  const [backfill, setBackfill] = useState(true)
  const [saving, setSaving] = useState(false)

  const loadMatch = async () => {
    setMatching(true)
    setMatchError(null)
    try {
      const r = await matchScheduleEntry(entry.bangumiId)
      setMatch(r)
      setCandidateId(r.candidates[0].tmdbId)
      setSeasonNumber(r.candidates[0].suggestedSeason)
    } catch (e) {
      setMatchError(e)
    } finally {
      setMatching(false)
    }
  }

  useEffect(() => {
    if (!open) return
    setStep(0)
    setFinder({ primary: null, backup: null, filter: "", offset: 0 })
    setMode("auto")
    setBackfill(true)
    if (entry) {
      setMatch(null)
      loadMatch()
    } else if (tmdb) {
      setMatch({ entry: null, candidates: [{ ...tmdb, confidence: "high", suggestedSeason: initialSeason || tmdb.seasons[tmdb.seasons.length - 1].number }] })
      setCandidateId(tmdb.tmdbId)
      setSeasonNumber(initialSeason || tmdb.seasons[tmdb.seasons.length - 1].number)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, entry?.bangumiId, tmdb?.tmdbId])

  const candidate = match?.candidates.find((c) => c.tmdbId === candidateId)
  const season = candidate?.seasons.find((s) => s.number === seasonNumber)
  const previousSeasonEpisodes = useMemo(
    () => (candidate ? candidate.seasons.filter((s) => s.number < seasonNumber).reduce((n, s) => n + s.episodeCount, 0) : 0),
    [candidate, seasonNumber],
  )
  const query = useMemo(
    () =>
      candidate && season
        ? {
            tmdbId: candidate.tmdbId,
            tvdbId: candidate.tvdbId,
            nameZh: candidate.nameZh + (seasonNumber > 1 ? ` 第${"一二三四五六"[seasonNumber - 1]}季` : ""),
            nameOriginal: candidate.nameOriginal,
            seasonNumber,
            episodeCount: season.episodeCount,
            premiere: season.airDate,
            previousSeasonEpisodes,
            noAni: !!entry?.noAni,
          }
        : null,
    [candidate, season, seasonNumber, previousSeasonEpisodes, entry],
  )

  const showName = title(entry || tmdb)

  const submit = async () => {
    setSaving(true)
    try {
      const link = finder.primary ? { ...finder.primary.link, filter: finder.filter } : null
      const r = await trackAnime({
        tmdbId: candidate.tmdbId, tvdbId: candidate.tvdbId, tvdbName: candidate.tvdbName, nameZh: candidate.nameZh, nameOriginal: candidate.nameOriginal, year: candidate.firstAirYear,
        hue: candidate.hue, overview: candidate.overview, seasonNumber, episodeCount: season.episodeCount, premiere: season.airDate,
        link, offset: Number(finder.offset) || 0, mode, backfill, bangumiId: entry?.bangumiId, subtitle: finder.primary?.subtitleSource === "track" ? finder.subtitle || "track:zh-Hant" : "keep",
      })
      if (finder.backup) await addSeasonLink(r.seasonId, { ...finder.backup.link })
      toast({
        variant: "success",
        title: t("track.done", { name: title(candidate) }),
        description: r.queued ? t("track.doneQueued", { n: r.queued }) : !link ? t("track.doneNoLink") : mode === "manual" ? t("track.doneManual") : t("track.doneWaiting"),
        action: { label: t("track.open"), onClick: () => navigate(`/anime/${r.animeId}`) },
      })
      onTracked?.(r)
    } catch (e) {
      toast({ variant: "error", title: t(`errors.${e.code || "unknown"}`, e.detail || {}) })
    } finally {
      setSaving(false)
    }
  }

  const canNext = step === 0 ? !!season : step === 1 ? true : true

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="flex max-h-[90vh] flex-col gap-0 p-0 sm:max-w-3xl" data-testid="track-dialog">
        <DialogHeader className="border-b px-6 pb-4 pt-5">
          <DialogTitle className="pr-6 text-lg leading-snug">{t("track.title", { name: showName })}</DialogTitle>
          <DialogDescription className="sr-only">{t("track.title", { name: showName })}</DialogDescription>
          <ol className="mt-3 flex items-center gap-2 text-xs">
            {STEPS.map((s, i) => (
              <li key={s} className="flex items-center gap-2">
                <span
                  className={cn(
                    "flex size-5 items-center justify-center rounded-full border text-[11px] font-semibold",
                    i < step && "border-emerald-600 bg-emerald-600 text-white",
                    i === step && "border-primary bg-primary text-primary-foreground",
                    i > step && "text-muted-foreground",
                  )}
                >
                  {i < step ? <Check className="size-3" /> : i + 1}
                </span>
                <span className={cn(i === step ? "font-medium" : "text-muted-foreground")}>{t(`track.step.${s}`)}</span>
                {i < STEPS.length - 1 ? <span className="h-px w-6 bg-border" /> : null}
              </li>
            ))}
          </ol>
        </DialogHeader>

        <div className="min-h-[18rem] flex-1 overflow-y-auto px-6 py-5">
          {step === 0 ? (
            matching ? (
              <div className="flex items-center gap-2 py-16 text-sm text-muted-foreground justify-center">
                <Loader2 className="size-4 animate-spin" />
                {t("track.matching")}
              </div>
            ) : matchError ? (
              <ErrorState error={matchError} onRetry={loadMatch} compact />
            ) : match ? (
              <div className="space-y-4">
                {match.entry ? (
                  <p className="text-sm text-muted-foreground">{t("track.matchHint", { name: title(match.entry), ja: match.entry.nameJa })}</p>
                ) : null}
                <RadioGroup value={String(candidateId)} onValueChange={(v) => {
                  const c = match.candidates.find((x) => String(x.tmdbId) === v)
                  setCandidateId(c.tmdbId)
                  setSeasonNumber(c.suggestedSeason)
                }} className="gap-2">
                  {match.candidates.map((c) => (
                    <label
                      key={c.tmdbId}
                      htmlFor={`tm-${c.tmdbId}`}
                      className={cn(
                        "flex cursor-pointer items-center gap-4 rounded-lg border p-3 hover:bg-accent/40",
                        candidateId === c.tmdbId && "border-primary ring-1 ring-primary",
                      )}
                    >
                      <RadioGroupItem value={String(c.tmdbId)} id={`tm-${c.tmdbId}`} />
                      <PosterArt hue={c.hue} src={c.posterUrl} title={title(c)} className="w-12 shrink-0 rounded" />
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-semibold">{title(c)}</span>
                          {c.confidence === "high" ? (
                            <Badge className="h-5 bg-emerald-600 text-[10px] text-white">{t("track.bestMatch")}</Badge>
                          ) : (
                            <Badge variant="outline" className="h-5 text-[10px] text-muted-foreground">{t("track.lowMatch")}</Badge>
                          )}
                        </div>
                        <p className="truncate text-xs text-muted-foreground">
                          {c.nameOriginal} · {c.firstAirYear} · TMDB {c.tmdbId}
                        </p>
                        <p className="mt-0.5 text-xs text-muted-foreground">
                          {c.seasons.map((s) => t("track.seasonShort", { n: s.number, eps: s.episodeCount })).join("　")}
                        </p>
                      </div>
                    </label>
                  ))}
                </RadioGroup>
                {candidate ? (
                  <div className="flex flex-wrap items-center gap-3 rounded-lg bg-muted/50 p-3">
                    <Label className="text-sm">{t("track.whichSeason")}</Label>
                    <Select value={String(seasonNumber)} onValueChange={(v) => setSeasonNumber(Number(v))}>
                      <SelectTrigger className="h-8 w-56 bg-background">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        {candidate.seasons.map((s) => (
                          <SelectItem key={s.number} value={String(s.number)}>
                            {t("track.seasonOption", { n: s.number, eps: s.episodeCount, date: formatDate(s.airDate, language) })}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                    {match.entry && seasonNumber !== candidate.suggestedSeason ? (
                      <span className="flex items-center gap-1 text-xs text-amber-700">
                        <AlertTriangle className="size-3.5" />
                        {t("track.seasonWarn", { n: candidate.suggestedSeason })}
                      </span>
                    ) : (
                      <span className="text-xs text-muted-foreground">{t("track.seasonWhy")}</span>
                    )}
                  </div>
                ) : null}
              </div>
            ) : null
          ) : null}

          {step === 1 && query ? <ReleaseFinder query={query} value={finder} onChange={setFinder} /> : null}

          {step === 2 ? (
            <div className="space-y-5">
              <RadioGroup value={mode} onValueChange={setMode} className="grid gap-2 sm:grid-cols-2">
                {[
                  { v: "auto", icon: Zap },
                  { v: "manual", icon: Hand },
                ].map(({ v, icon: Icon }) => (
                  <label key={v} htmlFor={`mode-${v}`} className={cn("flex cursor-pointer gap-3 rounded-lg border p-4 hover:bg-accent/40", mode === v && "border-primary ring-1 ring-primary")}>
                    <RadioGroupItem value={v} id={`mode-${v}`} className="mt-0.5" />
                    <div>
                      <p className="flex items-center gap-1.5 font-medium"><Icon className="size-4" />{t(`mode.${v}`)}</p>
                      <p className="mt-1 text-xs text-muted-foreground">{t(`mode.${v}Desc`)}</p>
                    </div>
                  </label>
                ))}
              </RadioGroup>
              {mode === "auto" && finder.primary ? (
                <label className="flex items-center gap-2 text-sm">
                  <Checkbox checked={backfill} onCheckedChange={(v) => setBackfill(!!v)} />
                  {t("track.backfill", { n: finder.primary.episodes.length })}
                </label>
              ) : null}
              <div className="rounded-lg border bg-muted/30 p-4 text-sm">
                <p className="mb-2 font-medium">{t("track.summary")}</p>
                <dl className="grid grid-cols-[7rem_1fr] gap-y-1.5 text-sm">
                  <dt className="text-muted-foreground">{t("track.sumAnime")}</dt>
                  <dd>{title(candidate)} · {t("common.seasonN", { n: seasonNumber })}</dd>
                  <dt className="text-muted-foreground">{t("track.sumLinks")}</dt>
                  <dd>
                    {finder.primary ? `#1 ${finder.primary.group.name}` : t("track.sumNoLink")}
                    {finder.backup ? `\u3000#2 ${finder.backup.group.name}` : ""}
                  </dd>
                  {finder.primary?.subtitleSource === "track" ? (
                    <>
                      <dt className="text-muted-foreground">{t("track.sumSubs")}</dt>
                      <dd data-testid="summary-subs">{t("track.sumSubsValue", { kind: t(`episodes.subs.kind.${finder.subtitle || "track:zh-Hant"}`) })}</dd>
                    </>
                  ) : null}
                  <dt className="text-muted-foreground">{t("finder.offset")}</dt>
                  <dd className="tabular-nums">{Number(finder.offset) || 0}</dd>
                  <dt className="text-muted-foreground">{t("track.sumFolder")}</dt>
                  <dd className="break-all font-mono text-xs">/media/{candidate?.tvdbName} ({candidate?.firstAirYear}) [tvdb-{candidate?.tvdbId}]/Season {String(seasonNumber).padStart(2, "0")}/{candidate?.tvdbName} - S{String(seasonNumber).padStart(2, "0")}E01 - …</dd>
                </dl>
              </div>
            </div>
          ) : null}
        </div>

        <DialogFooter className="border-t px-6 py-3.5">
          {step > 0 ? (
            <Button variant="ghost" onClick={() => setStep(step - 1)} disabled={saving}>
              {t("common.back")}
            </Button>
          ) : null}
          <div className="flex-1" />
          {step < 2 ? (
            <Button onClick={() => setStep(step + 1)} disabled={!canNext || matching} data-testid="track-next">
              {step === 1 && !finder.primary ? t("track.nextWithoutLink") : t("common.next")}
            </Button>
          ) : (
            <Button onClick={submit} disabled={saving} data-testid="track-submit">
              {saving ? <Loader2 className="animate-spin" /> : <Check />}
              {t("track.submit")}
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
