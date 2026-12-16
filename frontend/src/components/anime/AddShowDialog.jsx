import { useEffect, useState } from "react"
import { useNavigate } from "react-router"
import { CalendarDays, Check, Loader2, Search, X } from "lucide-react"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Button } from "@/components/ui/button"
import { Badge } from "@/components/ui/badge"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { addAnime, matchScheduleEntry } from "@/api/client"
import { useT } from "@/i18n"
import { ErrorState, PosterArt, useToast } from "@/components/common"
import { formatDate } from "@/lib/format"
import { cn } from "@/lib/utils"

/**
 * Add a Schedule show nobody added yet: AutoAnime's match first, your own TMDB search under it to pick another,
 * then Add and open. Adding saves the show and its seasons only; tracking happens on the show's page.
 */
export function AddShowDialog({ entry, open, onOpenChange }) {
  const { t, language, title } = useT()
  const toast = useToast()
  const navigate = useNavigate()
  const [match, setMatch] = useState(null)
  const [matchError, setMatchError] = useState(null)
  const [matching, setMatching] = useState(false)
  const [q, setQ] = useState("")
  const [found, setFound] = useState(null)
  const [searchError, setSearchError] = useState(null)
  const [searching, setSearching] = useState(false)
  const [pickedId, setPickedId] = useState(null)
  const [seasonNumber, setSeasonNumber] = useState(1)
  const [saving, setSaving] = useState(false)

  const pick = (c) => {
    setPickedId(c.tmdbId)
    setSeasonNumber(c.suggestedSeason)
  }

  const loadMatch = async () => {
    setMatching(true)
    setMatchError(null)
    try {
      const r = await matchScheduleEntry(entry.bangumiId)
      setMatch(r)
      if (r.candidates[0]) pick(r.candidates[0])
    } catch (e) {
      setMatchError(e)
    } finally {
      setMatching(false)
    }
  }

  const search = async () => {
    if (!q.trim()) return
    setSearching(true)
    setSearchError(null)
    try {
      const r = await matchScheduleEntry(entry.bangumiId, q.trim())
      setFound(r.candidates)
      if (r.candidates[0] && !match?.candidates.length) pick(r.candidates[0])
    } catch (e) {
      setSearchError(e)
    } finally {
      setSearching(false)
    }
  }

  useEffect(() => {
    if (!open || !entry) return
    setMatch(null)
    setFound(null)
    setSearchError(null)
    setPickedId(null)
    setQ("")
    loadMatch()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, entry?.bangumiId])

  const all = [...(match?.candidates || []), ...(found || [])]
  const picked = all.find((c) => c.tmdbId === pickedId)

  const submit = async () => {
    setSaving(true)
    try {
      const r = await addAnime({ tmdbId: picked.tmdbId, bangumiId: entry.bangumiId, seasonNumber })
      if (!picked.inLibrary) toast({ variant: "success", title: t("add.added", { name: title(picked) }) })
      onOpenChange(false)
      navigate(`/anime/${r.animeId}?season=${r.seasonNumber}`)
    } catch (e) {
      toast({ variant: "error", title: t(`errors.${e.code || "unknown"}`, e.detail || {}) })
    } finally {
      setSaving(false)
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="flex max-h-[90vh] flex-col gap-0 p-0 sm:max-w-3xl" data-testid="add-show-dialog">
        <DialogHeader className="border-b px-6 pb-4 pt-5">
          <DialogTitle className="pr-6 text-lg leading-snug">{entry ? t("add.title", { name: title(entry) }) : null}</DialogTitle>
          <DialogDescription className="sr-only">{entry ? t("add.hint", { name: title(entry), ja: entry.nameJa }) : null}</DialogDescription>
          {entry ? (
            <div className="mt-3 flex items-center gap-3">
              <PosterArt hue={entry.hue} src={entry.posterUrl} title={title(entry)} className="w-10 shrink-0 rounded" />
              <div className="min-w-0 text-xs text-muted-foreground">
                <p className="truncate">{entry.nameJa}</p>
                <p className="mt-0.5 flex items-center gap-1">
                  <CalendarDays className="size-3.5" />
                  {entry.weekday ? `${t(`weekday.long.${entry.weekday}`)} · ` : ""}
                  {entry.premiere ? t("wall.premiere", { date: formatDate(entry.premiere, language) }) : t("anime.noDate")}
                </p>
              </div>
            </div>
          ) : null}
        </DialogHeader>

        <div className="min-h-[18rem] flex-1 space-y-5 overflow-y-auto px-6 py-5">
          <RadioGroup value={pickedId ? String(pickedId) : ""} onValueChange={(v) => pick(all.find((c) => String(c.tmdbId) === v))} className="gap-5">
            <section className="min-w-0 space-y-2">
              <h3 className="text-sm font-medium">{t("add.auto")}</h3>
              {matching ? (
                <div className="flex items-center justify-center gap-2 rounded-lg border border-dashed py-10 text-sm text-muted-foreground" data-testid="add-matching">
                  <Loader2 className="size-4 animate-spin" />
                  {t("add.matching")}
                </div>
              ) : matchError ? (
                <ErrorState error={matchError} onRetry={loadMatch} compact />
              ) : match && !match.candidates.length ? (
                <p className="rounded-lg border border-dashed px-4 py-6 text-center text-sm text-muted-foreground" data-testid="add-none">
                  {t("add.none", { name: title(entry), ja: entry.nameJa })}
                </p>
              ) : (
                match?.candidates.map((c) => <Candidate key={c.tmdbId} c={c} picked={pickedId === c.tmdbId} showConfidence />)
              )}
            </section>

            <section className="min-w-0 space-y-2">
              <h3 className="text-sm font-medium">{match && !match.candidates.length ? t("add.searchTitleAlone") : t("add.searchTitle")}</h3>
              <form
                className="flex gap-2"
                onSubmit={(e) => {
                  e.preventDefault()
                  search()
                }}
              >
                <div className="relative flex-1">
                  <Search className="absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
                  <Input
                    value={q}
                    onChange={(e) => setQ(e.target.value)}
                    placeholder={t("add.searchPlaceholder")}
                    className="h-9 pl-9"
                    autoFocus={!!match && !match.candidates.length}
                    data-testid="add-search"
                  />
                </div>
                <Button type="submit" variant="outline" className="h-9" disabled={searching || !q.trim()} data-testid="add-search-go">
                  {searching ? <Loader2 className="animate-spin" /> : <Search />}
                  {t("search.button")}
                </Button>
              </form>
              {searchError ? (
                <ErrorState error={searchError} onRetry={search} compact />
              ) : found && !found.length ? (
                <p className="py-3 text-center text-sm text-muted-foreground" data-testid="add-search-none">{t("add.searchNone", { q })}</p>
              ) : found ? (
                <div className="space-y-2" data-testid="add-search-results">
                  {found.map((c) => <Candidate key={c.tmdbId} c={c} picked={pickedId === c.tmdbId} />)}
                </div>
              ) : null}
            </section>
          </RadioGroup>

          {picked ? (
            <div className="flex flex-wrap items-center gap-3 rounded-lg bg-muted/50 p-3">
              <Label className="text-sm">{t("add.season")}</Label>
              <Select value={String(seasonNumber)} onValueChange={(v) => setSeasonNumber(Number(v))}>
                <SelectTrigger className="h-8 w-72 bg-background" data-testid="add-season">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {picked.seasons.map((s) => (
                    <SelectItem key={s.number} value={String(s.number)}>
                      {t("track.seasonOption", { n: s.number, eps: s.episodeCount, date: s.airDate ? formatDate(s.airDate, language) : t("anime.noDate") })}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              {seasonNumber === picked.suggestedSeason ? (
                <span className="text-xs text-muted-foreground">{t("add.seasonWhy")}</span>
              ) : (
                <span className="text-xs text-amber-700">{t("track.seasonWarn", { n: picked.suggestedSeason })}</span>
              )}
            </div>
          ) : null}
        </div>

        <DialogFooter className="items-center border-t px-6 py-3.5">
          <p className="mr-auto max-w-md text-xs text-muted-foreground">{t("add.note")}</p>
          <Button variant="ghost" onClick={() => onOpenChange(false)} disabled={saving}>{t("common.cancel")}</Button>
          <Button onClick={submit} disabled={!picked || saving} data-testid="add-submit">
            {saving ? <Loader2 className="animate-spin" /> : <Check />}
            {picked?.inLibrary ? t("add.open") : t("add.submit")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** One TMDB show to pick. `value` when the same show can be on the list twice; `mark` goes beside its name, `children` under it. */
export function Candidate({ c, picked, value = String(c.tmdbId), showConfidence = false, mark, children }) {
  const { t, title } = useT()
  const days = c.why?.premiereDays
  return (
    <label
      htmlFor={`add-${value}`}
      className={cn("flex min-w-0 cursor-pointer items-center gap-4 rounded-lg border p-3 transition-colors hover:bg-accent/40", picked && "border-primary ring-1 ring-primary")}
      data-testid={`add-candidate-${value}`}
    >
      <RadioGroupItem value={value} id={`add-${value}`} />
      <PosterArt hue={c.hue} src={c.posterUrl} title={title(c)} className="w-12 shrink-0 rounded" />
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-semibold">{title(c)}</span>
          {showConfidence ? (
            c.confidence === "high" ? (
              <Badge className="h-5 bg-emerald-600 text-[10px] text-white">{t("track.bestMatch")}</Badge>
            ) : (
              <Badge variant="outline" className="h-5 border-amber-300 text-[10px] text-amber-800 dark:text-amber-200">{t("track.lowMatch")}</Badge>
            )
          ) : null}
          {c.inLibrary ? <Badge variant="outline" className="h-5 border-emerald-300 text-[10px] text-emerald-700">{t("add.inLibrary")}</Badge> : null}
          {mark}
        </div>
        <p className="truncate text-xs text-muted-foreground">
          {c.nameOriginal} · {c.firstAirYear} · TMDB {c.tmdbId}
        </p>
        <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
          {c.why ? (
            <>
              <Why ok={c.why.sameName}>{c.why.sameName ? t("add.why.sameName") : t("add.why.otherName")}</Why>
              <Why ok={days !== null && days <= 21}>
                {days === null ? t("add.why.noDate") : days === 0 ? t("add.why.sameDay") : days <= 21 ? t("add.why.daysApart", { n: days }) : t("add.why.farApart")}
              </Why>
            </>
          ) : null}
          <span className="text-muted-foreground">{c.seasons.map((s) => t("track.seasonShort", { n: s.number, eps: s.episodeCount })).join("　")}</span>
        </div>
        {children}
      </div>
    </label>
  )
}

function Why({ ok, children }) {
  return (
    <span className={cn("inline-flex items-center gap-1", ok ? "text-emerald-700 dark:text-emerald-400" : "text-muted-foreground")}>
      {ok ? <Check className="size-3" /> : <X className="size-3" />}
      {children}
    </span>
  )
}
