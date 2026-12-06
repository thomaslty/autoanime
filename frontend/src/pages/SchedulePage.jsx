import { useMemo, useState } from "react"
import { useNavigate, useSearchParams } from "react-router"
import { AlertTriangle, ArrowDownToLine, ChevronLeft, ChevronRight, PackagePlus, Plus, Search, Sparkles } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { getScheduleWall, getSettings, listScheduleSeasons, now, syncSchedule } from "@/api/client"
import { useApi, useEvents } from "@/hooks/useApi"
import { useT } from "@/i18n"
import { ErrorState, GridSkeleton, PageHeader, PosterArt, TvdbAttribution, WeekdayBadge } from "@/components/common"
import { TrackDialog } from "@/components/anime/TrackDialog"
import { BackfillDialog } from "@/components/anime/BackfillDialog"
import { ScheduleSyncButton } from "@/components/anime/ScheduleSyncButton"
import { airSlot, formatMonthDay } from "@/lib/format"
import { cn } from "@/lib/utils"

const CURRENT = "2026-10"

export function SchedulePage() {
  const { t, language } = useT()
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const seasonKey = params.get("season") || CURRENT
  const [sort, setSort] = useState("weekly")
  const [filter, setFilter] = useState("all")
  const [query, setQuery] = useState("")
  const [lateNight, setLateNight] = useState(null)
  const [tracking, setTracking] = useState(null)
  const [backfilling, setBackfilling] = useState(null)

  const seasons = useApi(listScheduleSeasons, [])
  const settings = useApi(getSettings, [])
  const wall = useApi(() => getScheduleWall(seasonKey), [seasonKey])
  useEvents((e) => {
    if (e.type === "episode.updated") wall.reload({ quiet: true })
  })
  const late = lateNight || settings.data?.lateNight || "same_night"

  const index = seasons.data || []
  const pos = index.findIndex((s) => s.key === seasonKey)
  const goSeason = (key) => setParams(key === CURRENT ? {} : { season: key })

  const entries = useMemo(() => {
    let list = (wall.data?.entries || []).map((e) => ({ ...e, slot: airSlot(e.weekday, e.time, late) }))
    if (filter === "tracked") list = list.filter((e) => e.status.tracked)
    if (filter === "untracked") list = list.filter((e) => !e.status.tracked)
    if (filter === "attention") list = list.filter((e) => e.status.attention)
    if (query.trim()) list = list.filter((e) => e.nameZh.includes(query.trim()) || e.nameJa.includes(query.trim()))
    // a show with no known day (a backup site gave no start date) goes after Sunday
    const bySlot = (a, b) => (a.slot.weekday || 8) - (b.slot.weekday || 8) || a.slot.minutes - b.slot.minutes
    if (sort === "weekly") list.sort(bySlot)
    if (sort === "premiere") list.sort((a, b) => (b.premiere || "").localeCompare(a.premiere || "") || bySlot(a, b))
    if (sort === "tracked") list.sort((a, b) => Number(b.status.tracked) - Number(a.status.tracked) || bySlot(a, b))
    return list
  }, [wall.data, filter, query, sort, late])

  const counts = useMemo(() => {
    const all = wall.data?.entries || []
    return {
      all: all.length,
      tracked: all.filter((e) => e.status.tracked).length,
      untracked: all.filter((e) => !e.status.tracked).length,
      attention: all.filter((e) => e.status.attention).length,
    }
  }, [wall.data])

  const season = wall.data?.season || index[pos]
  const today = ((now().getDay() + 6) % 7) + 1

  const groups = useMemo(() => {
    if (sort !== "weekly") return [{ key: "all", items: entries }]
    const map = new Map()
    for (const e of entries) {
      if (!map.has(e.slot.weekday)) map.set(e.slot.weekday, [])
      map.get(e.slot.weekday).push(e)
    }
    return [...map.entries()].map(([weekday, items]) => ({ key: weekday, weekday, items }))
  }, [entries, sort])

  const openEntry = (e) => {
    if (e.status.tracked) navigate(`/anime/${e.status.animeId}`)
    else setTracking(e)
  }

  return (
    <div>
      <PageHeader
        title={season ? t("wall.title", { year: season.year, month: season.month }) : t("nav.wall")}
        description={
          season
            ? t("wall.subtitle", { quarter: t(`quarter.${season.quarter}`), total: counts.all, tracked: counts.tracked })
            : null
        }
        actions={
          <div className="flex items-center gap-1">
            <Button variant="outline" size="icon-sm" disabled={pos < 0 || pos >= index.length - 1} onClick={() => goSeason(index[pos + 1].key)} aria-label={t("wall.older")}>
              <ChevronLeft />
            </Button>
            <Select value={seasonKey} onValueChange={goSeason}>
              <SelectTrigger className="h-8 w-[11.5rem]" data-testid="season-select">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {index.map((s) => (
                  <SelectItem key={s.key} value={s.key}>
                    {t("wall.seasonOption", { year: s.year, month: s.month, quarter: t(`quarter.${s.quarter}`) })}
                    {s.current ? ` · ${t("wall.current")}` : s.upcoming ? ` · ${t("wall.upcoming")}` : ""}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <Button variant="outline" size="icon-sm" disabled={pos <= 0} onClick={() => goSeason(index[pos - 1].key)} aria-label={t("wall.newer")}>
              <ChevronRight />
            </Button>
            <div className="ml-2">
              <ScheduleSyncButton sync={(site) => syncSchedule(seasonKey, site)} onSynced={() => wall.reload({ quiet: true })} />
            </div>
          </div>
        }
      >
        <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-3">
          <div className="flex items-center gap-2">
            <span className="text-xs text-muted-foreground">{t("wall.sort")}</span>
            <Tabs value={sort} onValueChange={setSort}>
              <TabsList className="h-8">
                <TabsTrigger value="weekly" className="text-xs">{t("wall.sortWeekly")}</TabsTrigger>
                <TabsTrigger value="premiere" className="text-xs">{t("wall.sortPremiere")}</TabsTrigger>
                <TabsTrigger value="tracked" className="text-xs">{t("wall.sortTracked")}</TabsTrigger>
              </TabsList>
            </Tabs>
          </div>
          <div className="flex items-center gap-2">
            <span className="text-xs text-muted-foreground">{t("wall.lateNight")}</span>
            <Tabs value={late} onValueChange={setLateNight}>
              <TabsList className="h-8">
                <TabsTrigger value="same_night" className="text-xs">{t("wall.sameNight")}</TabsTrigger>
                <TabsTrigger value="next_day" className="text-xs">{t("wall.nextDay")}</TabsTrigger>
              </TabsList>
            </Tabs>
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            {["all", "tracked", "untracked", "attention"].map((f) => (
              <button
                key={f}
                onClick={() => setFilter(f)}
                className={cn(
                  "inline-flex h-7 items-center gap-1.5 rounded-full border px-3 text-xs font-medium transition-colors",
                  filter === f ? "border-primary bg-primary text-primary-foreground" : "bg-background hover:bg-accent",
                  f === "attention" && counts.attention > 0 && filter !== f && "border-amber-300 text-amber-800 dark:text-amber-200",
                )}
              >
                {f === "attention" ? <AlertTriangle className="size-3" /> : null}
                {t(`wall.filter.${f}`)}
                <span className="tabular-nums opacity-70">{counts[f]}</span>
              </button>
            ))}
          </div>
          <div className="relative ml-auto w-full sm:w-56">
            <Search className="absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
            <Input value={query} onChange={(e) => setQuery(e.target.value)} placeholder={t("wall.searchPlaceholder")} className="h-8 pl-8" />
          </div>
        </div>
      </PageHeader>

      <div className="px-6 py-5">
        {wall.loading && !wall.data ? (
          <GridSkeleton count={18} className="grid grid-cols-[repeat(auto-fill,minmax(150px,1fr))] gap-3" />
        ) : wall.error ? (
          <ErrorState error={wall.error} onRetry={() => wall.reload()} retrying={wall.loading} />
        ) : entries.length === 0 ? (
          <p className="py-16 text-center text-sm text-muted-foreground">{t("wall.noResults")}</p>
        ) : (
          <div className="space-y-6">
            {groups.map((g) => (
              <section key={g.key}>
                {g.key !== "all" ? (
                  <div className="mb-2 flex items-center gap-2">
                    <h2 className={cn("text-sm font-semibold", g.weekday === today && seasonKey === CURRENT && "text-foreground")}>
                      {g.weekday ? t(`weekday.long.${g.weekday}`) : t("wall.noDay")}
                    </h2>
                    {g.weekday === today && seasonKey === CURRENT ? (
                      <span className="rounded-full bg-primary px-2 py-0.5 text-[10px] font-semibold text-primary-foreground">{t("wall.today")}</span>
                    ) : null}
                    <span className="text-xs text-muted-foreground">{t("wall.countShows", { n: g.items.length })}</span>
                    <div className="h-px flex-1 bg-border" />
                  </div>
                ) : null}
                <div className="grid grid-cols-[repeat(auto-fill,minmax(150px,1fr))] gap-3">
                  {g.items.map((e) => (
                    <WallTile
                      key={e.bangumiId}
                      entry={e}
                      onOpen={() => openEntry(e)}
                      onBackfill={() => setBackfilling({ bangumiId: e.bangumiId, nameZh: e.nameZh, nameOriginal: e.nameJa, hue: e.hue, posterUrl: e.posterUrl })}
                      language={language}
                      upcoming={season?.upcoming}
                    />
                  ))}
                </div>
              </section>
            ))}
          </div>
        )}
        <p className="mt-8 text-center text-[11px] text-muted-foreground">{t("wall.attribution")} <TvdbAttribution /></p>
      </div>

      <TrackDialog
        entry={tracking}
        open={!!tracking}
        onOpenChange={(o) => !o && setTracking(null)}
        onTracked={() => {
          setTracking(null)
          wall.reload({ quiet: true })
        }}
      />
      <BackfillDialog show={backfilling} open={!!backfilling} onOpenChange={(o) => !o && setBackfilling(null)} />
    </div>
  )
}

function WallTile({ entry, onOpen, onBackfill, language, upcoming }) {
  const { t, title } = useT()
  const s = entry.status
  const attention = s.attention
  return (
    // A div, not a button: an untracked tile holds its own Backfill button.
    <div
      role="button"
      tabIndex={0}
      onClick={onOpen}
      onKeyDown={(ev) => {
        if (ev.target === ev.currentTarget && (ev.key === "Enter" || ev.key === " ")) {
          ev.preventDefault()
          onOpen()
        }
      }}
      data-testid={`tile-${entry.bangumiId}`}
      className={cn(
        "group relative cursor-pointer overflow-hidden rounded-md text-left outline-none transition-shadow focus-visible:ring-[3px] focus-visible:ring-ring/50",
        s.tracked ? "ring-2 ring-emerald-500/80" : "hover:shadow-lg",
        attention && "ring-2 ring-amber-500",
      )}
    >
      <PosterArt hue={entry.hue} src={entry.posterUrl} title={title(entry)} className="aspect-[3/4]">
        {/* premiere strip */}
        {entry.longRunning || entry.premiere ? (
          <div className="absolute left-0 top-0 rounded-br-md bg-black/45 px-2 py-1 text-[11px] font-medium text-white backdrop-blur-[2px]">
            {entry.longRunning ? t("wall.longRunning") : t("wall.premiere", { date: formatMonthDay(entry.premiere, language) })}
          </div>
        ) : null}
        {entry.slot.weekday ? <WeekdayBadge weekday={entry.slot.weekday} time={entry.slot.time} className="absolute right-0 top-0" /> : null}

        {/* bottom: title + your state */}
        <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/85 via-black/45 to-transparent px-2.5 pb-2 pt-10">
          <p className={cn("line-clamp-3 font-bold leading-snug text-white [text-shadow:0_1px_3px_rgb(0_0_0/0.6)]", title(entry).length > 18 ? "text-[13px]" : "text-[15px]")}>
            {title(entry)}
          </p>
          {s.tracked ? (
            <div className="mt-1.5 space-y-1">
              <div className="flex items-center justify-between gap-1 text-[11px] text-white/90">
                {attention ? (
                  <span className="inline-flex items-center gap-1 rounded bg-amber-500 px-1.5 py-px font-semibold text-amber-950">
                    <AlertTriangle className="size-3" />
                    {t(`attention.${attention.code}`, attention.detail || {})}
                  </span>
                ) : s.downloading ? (
                  <span className="inline-flex items-center gap-1 rounded bg-blue-500 px-1.5 py-px font-semibold text-white">
                    <ArrowDownToLine className="size-3 animate-pulse" />
                    {t("wall.downloading")}
                  </span>
                ) : s.newThisWeek ? (
                  <span className="inline-flex items-center gap-1 rounded bg-white px-1.5 py-px font-semibold text-emerald-700">
                    <Sparkles className="size-3" />
                    {t("wall.newThisWeek")}
                  </span>
                ) : (
                  <span className="rounded bg-emerald-500 px-1.5 py-px font-semibold text-white">{t("wall.tracked")}</span>
                )}
                <span className="tabular-nums font-semibold">
                  {s.owned}/{s.total ?? "?"}
                </span>
              </div>
              <div className="h-1 overflow-hidden rounded-full bg-white/25">
                <div className="h-full rounded-full bg-emerald-400" style={{ width: `${(s.owned / (s.total || s.aired || 1)) * 100}%` }} />
              </div>
            </div>
          ) : null}
        </div>

        {!s.tracked ? (
          <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 bg-black/40 opacity-0 transition-opacity group-hover:opacity-100 group-focus-within:opacity-100">
            <span className="inline-flex items-center gap-1 rounded-full bg-white px-3.5 py-1.5 text-sm font-semibold text-neutral-900 shadow-lg">
              <Plus className="size-4" />
              {upcoming ? t("wall.preTrack") : t("wall.track")}
            </span>
            {!upcoming ? (
              <button
                type="button"
                onClick={(ev) => {
                  ev.stopPropagation()
                  onBackfill()
                }}
                className="inline-flex items-center gap-1 rounded-full bg-black/55 px-3.5 py-1.5 text-sm font-semibold text-white shadow-lg ring-1 ring-white/70 backdrop-blur-sm transition-colors hover:bg-black/75 focus-visible:ring-2"
                data-testid={`backfill-${entry.bangumiId}`}
              >
                <PackagePlus className="size-4" />
                {t("backfill.button")}
              </button>
            ) : null}
          </div>
        ) : null}
      </PosterArt>
    </div>
  )
}
