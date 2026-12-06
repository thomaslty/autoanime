import { useEffect, useMemo, useState } from "react"
import { useNavigate } from "react-router"
import { Check, Hand, Loader2, Zap } from "lucide-react"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group"
import { addSeasonLink, trackAnime } from "@/api/client"
import { useT } from "@/i18n"
import { useToast } from "@/components/common"
import { ReleaseFinder } from "./ReleaseFinder"
import { cn } from "@/lib/utils"

const STEPS = ["releases", "mode"]

/**
 * Track one season of a show you added, from its page: the show is known already, so the dialog starts at finding
 * releases. `anime` is the page's show; `seasonNumber` the Untracked season you pressed Track on.
 */
export function TrackDialog({ anime, seasonNumber, open, onOpenChange, onTracked }) {
  const { t, title } = useT()
  const toast = useToast()
  const navigate = useNavigate()
  const [step, setStep] = useState(0)
  const [finder, setFinder] = useState({ primary: null, backup: null, filter: "", offset: 0 })
  const [mode, setMode] = useState("auto")
  const [backfill, setBackfill] = useState(true)
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    if (!open) return
    setStep(0)
    setFinder({ primary: null, backup: null, filter: "", offset: 0 })
    setMode("auto")
    setBackfill(true)
  }, [open, anime?.id, seasonNumber])

  const candidate = useMemo(
    () =>
      anime
        ? {
            tmdbId: anime.tmdbId, tvdbId: anime.tvdbId, tvdbName: anime.tvdbName, nameZh: anime.nameZh, nameOriginal: anime.nameOriginal,
            firstAirYear: anime.year, hue: anime.hue, overview: anime.overview,
            seasons: anime.seasons.map((s) => ({ number: s.number, episodeCount: s.episodeCount, airDate: s.premiere })),
          }
        : null,
    [anime],
  )
  const season = candidate?.seasons.find((s) => s.number === seasonNumber)
  const previousSeasonEpisodes = useMemo(
    () => (candidate ? candidate.seasons.filter((s) => s.number > 0 && s.number < seasonNumber).reduce((n, s) => n + s.episodeCount, 0) : 0),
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
          }
        : null,
    [candidate, season, seasonNumber, previousSeasonEpisodes],
  )

  const showName = anime ? title(anime) : ""

  const submit = async () => {
    setSaving(true)
    try {
      const link = finder.primary ? { ...finder.primary.link, filter: finder.filter } : null
      const r = await trackAnime({
        tmdbId: candidate.tmdbId, tvdbId: candidate.tvdbId, tvdbName: candidate.tvdbName, nameZh: candidate.nameZh, nameOriginal: candidate.nameOriginal, year: candidate.firstAirYear,
        hue: candidate.hue, overview: candidate.overview, seasonNumber, episodeCount: season.episodeCount, premiere: season.airDate,
        link, offset: Number(finder.offset) || 0, mode, backfill, subtitle: (finder.primary?.subtitleSource === "track" && finder.subtitle) || "track:zh-Hant",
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


  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="flex max-h-[90vh] flex-col gap-0 p-0 sm:max-w-3xl" data-testid="track-dialog">
        <DialogHeader className="border-b px-6 pb-4 pt-5">
          <DialogTitle className="pr-6 text-lg leading-snug">{t("track.titleSeason", { n: seasonNumber, name: showName })}</DialogTitle>
          <DialogDescription className="sr-only">{t("track.titleSeason", { n: seasonNumber, name: showName })}</DialogDescription>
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
          {step === 0 && query ? <ReleaseFinder query={query} value={finder} onChange={setFinder} /> : null}

          {step === 1 ? (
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
          {step < STEPS.length - 1 ? (
            <Button onClick={() => setStep(step + 1)} data-testid="track-next">
              {!finder.primary ? t("track.nextWithoutLink") : t("common.next")}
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
