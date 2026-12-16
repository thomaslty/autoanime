import { useEffect, useMemo, useState } from "react"
import { Link, useNavigate, useParams, useSearchParams } from "react-router"
import {
  AlertTriangle, ArrowDown, ArrowLeft, ArrowUp, Ban, CalendarDays, Check, CircleDashed, Download, ExternalLink, FolderOpen, Hand, History, Link2, Loader2, MoreHorizontal,
  Package, PackagePlus, Pencil, Plus, RefreshCw, RotateCcw, Rss, Save, Sparkles, Trash2, Zap,
} from "lucide-react"
import { Button } from "@/components/ui/button"
import { Badge } from "@/components/ui/badge"
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Progress } from "@/components/ui/progress"
import { Skeleton } from "@/components/ui/skeleton"
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip"
import { Select, SelectContent, SelectGroup, SelectItem, SelectLabel, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import {
  addCollection, addSeasonLink, checkSeasonNow, deleteEpisodeFile, downloadEpisode, getAnime, getLinkSubgroup, keepEpisodeFile, now, redownloadEpisode, removeSeasonLink,
  reorderSeasonLinks, retryEpisodeMedia, skipEpisode, syncSeasonSchedule, trackAnime, updateAnime, updateEpisode, updateSeason, updateSeasonLink,
} from "@/api/client"
import { useApi, useEvents } from "@/hooks/useApi"
import { useT } from "@/i18n"
import { EpisodeStateBadge, ErrorState, FilterText, Mono, PosterArt, useToast } from "@/components/common"
import { ConfirmDialog, OverrideDialog, ReleasesDialog, SOURCE_ICON } from "@/components/anime/EpisodeDialogs"
import { ReleaseFinder, subtitleKinds } from "@/components/anime/ReleaseFinder"
import { MediaLine } from "@/components/anime/MediaLine"
import { ScheduleSyncButton } from "@/components/anime/ScheduleSyncButton"
import { BackfillDialog } from "@/components/anime/BackfillDialog"
import { RecognizeSubgroupDialog } from "@/components/anime/RecognizeSubgroupDialog"
import { formatAgo, formatBytes, formatDate, formatMonthDay, formatRate, pad2 } from "@/lib/format"
import { cn } from "@/lib/utils"

export function AnimeDetailPage() {
  const { id } = useParams()
  const { t, language, title } = useT()
  const toast = useToast()
  const [params, setParams] = useSearchParams()
  const { data: anime, error, loading, reload, setData } = useApi(() => getAnime(id), [id])
  const [renaming, setRenaming] = useState(false)
  const [backfilling, setBackfilling] = useState(false)
  // the show and season the window opened on: live torrent events remake `anime` every second, which would restart it
  const [backfill, setBackfill] = useState(null)

  const seasonNo = Number(params.get("season")) || anime?.seasons[anime.seasons.length - 1]?.number
  const season = anime?.seasons.find((s) => s.number === seasonNo)

  // a season from a PATCH or a link route has no schedule line: keep the one the page has
  const patchSeason = (next) => setData((a) => ({ ...a, seasons: a.seasons.map((s) => (s.id === next.id ? { ...s, ...next } : s)) }))
  const patchEpisode = (seasonId, ep) =>
    setData((a) =>
      a
        ? { ...a, seasons: a.seasons.map((s) => (s.id === seasonId ? { ...s, episodes: s.episodes.map((e) => (e.id === ep.id ? ep : e)) } : s)) }
        : a,
    )

  useEvents((e) => {
    if (!anime) return
    if (e.type === "episode.updated" && e.payload.animeId === anime.id) patchEpisode(e.payload.seasonId, e.payload.episode)
    if (e.type === "season.updated" && anime.seasons.some((s) => s.id === e.payload.seasonId)) reload({ quiet: true })
    if (e.type === "torrent.updated" && e.payload.animeId === anime.id) {
      const tor = e.payload
      setData((a) => ({
        ...a,
        seasons: a.seasons.map((s) =>
          s.id === tor.seasonId
            ? { ...s, episodes: s.episodes.map((ep) => (ep.torrentId === tor.id ? { ...ep, progress: tor.progress, downRate: tor.state === "downloading" ? tor.downRate : 0 } : ep)) }
            : s,
        ),
      }))
    }
  })

  if (loading && !anime) return <DetailSkeleton />
  if (error) return <ErrorState error={error} onRetry={reload} />
  if (!anime) return null

  return (
    <div className="pb-16">
      <div className="border-b bg-gradient-to-b from-muted/60 to-background px-6 pb-6 pt-4">
        <Link to="/anime" className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
          <ArrowLeft className="size-4" />
          {t("nav.library")}
        </Link>
        <div className="mt-4 flex flex-col gap-6 sm:flex-row">
          <PosterArt hue={anime.hue} src={anime.posterUrl} title={title(anime)} className="w-36 shrink-0 rounded-lg shadow-md sm:w-40" />
          <div className="min-w-0 flex-1">
            <div className="flex items-start gap-2">
              <h1 className="text-2xl font-bold leading-tight tracking-tight" data-testid="anime-title">{title(anime)}</h1>
              <Button variant="ghost" size="icon-sm" onClick={() => setRenaming(true)} aria-label={t("anime.rename")}>
                <Pencil />
              </Button>
            </div>
            <p className="mt-1 text-sm text-muted-foreground">{anime.nameOriginal}{anime.nameEn && anime.nameEn !== anime.nameOriginal ? ` · ${anime.nameEn}` : ""}</p>
            <div className="mt-3 flex flex-wrap items-center gap-2">
              <Badge className={cn(anime.airing === "airing" ? "bg-emerald-600 text-white" : "bg-secondary text-secondary-foreground")}>
                {t(`airing.${anime.airing}`)}
              </Badge>
              <Badge variant="outline">{anime.year}</Badge>
              <Badge variant="outline" asChild>
                <a href={`https://www.themoviedb.org/tv/${anime.tmdbId}`} target="_blank" rel="noreferrer">
                  TMDB {anime.tmdbId}
                  <ExternalLink />
                </a>
              </Badge>
            </div>
            {anime.overview ? <p className="mt-3 max-w-3xl text-sm leading-relaxed text-muted-foreground">{anime.overview}</p> : null}
            <p className="mt-3 flex items-start gap-1.5 text-xs text-muted-foreground">
              <FolderOpen className="mt-0.5 size-3.5 shrink-0" />
              <span className="break-all font-mono">{anime.folder}</span>
              {anime.seasons.some((s) => s.tracked) ? null : <span className="shrink-0">· {t("anime.folderLater")}</span>}
            </p>
            {anime.seasons.some((s) => s.tracked) ? null : (
              <p className="mt-4 text-xs text-muted-foreground" data-testid="no-season-tracked">{t("anime.noSeasonTracked")}</p>
            )}
          </div>
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3 px-6 pt-4">
        <Tabs value={String(seasonNo)} onValueChange={(v) => setParams({ season: v }, { replace: true })}>
          <TabsList>
            {anime.seasons.map((s) =>
              s.tracked ? (
                <TabsTrigger key={s.number} value={String(s.number)} className="gap-1.5" data-testid={`season-tab-${s.number}`}>
                  {t("common.seasonN", { n: s.number })}
                  {s.summary.attention ? <AlertTriangle className="size-3.5 text-amber-600" /> : null}
                  <span className="text-xs tabular-nums text-muted-foreground">{s.summary.owned}/{s.summary.total}</span>
                </TabsTrigger>
              ) : (
                <TabsTrigger key={s.number} value={String(s.number)} className="gap-1.5 text-muted-foreground" data-testid={`season-tab-${s.number}`}>
                  <CircleDashed className="size-3.5" />
                  {t("common.seasonN", { n: s.number })}
                  <span className="text-xs">{t("anime.untracked")}</span>
                </TabsTrigger>
              ),
            )}
          </TabsList>
        </Tabs>
        {season?.tracked ? (
          <Button size="sm" variant="outline" onClick={() => { setBackfill({ show: anime, season }); setBackfilling(true) }} data-testid="backfill-season">
            <PackagePlus />
            {t("backfill.season", { n: season.number })}
          </Button>
        ) : null}
      </div>

      {season && !season.tracked ? (
        <UntrackedPanel key={season.number} anime={anime} season={season} language={language} onTracked={() => reload({ quiet: true })} />
      ) : season ? (
        <SeasonPanel
          key={season.id}
          anime={anime}
          season={season}
          onSeason={patchSeason}
          onEpisode={(ep) => patchEpisode(season.id, ep)}
          toast={toast}
          language={language}
        />
      ) : null}

      <RenameDialog
        open={renaming}
        onOpenChange={setRenaming}
        anime={anime}
        onSaved={(name) => {
          setData((a) => ({ ...a, nameZh: name }))
          toast({ variant: "success", title: t("anime.renamed") })
        }}
      />
      <BackfillDialog show={backfill?.show} season={backfill?.season} open={backfilling} onOpenChange={setBackfilling} />
    </div>
  )
}

function SeasonPanel({ anime, season, onSeason, onEpisode, toast, language }) {
  const { t } = useT()
  const [offset, setOffset] = useState(season.offset)
  const [busy, setBusy] = useState(null)
  const [adding, setAdding] = useState(false)
  const [editLink, setEditLink] = useState(null)
  const [removing, setRemoving] = useState(null)
  const [releasesFor, setReleasesFor] = useState(null)
  const [overrideFor, setOverrideFor] = useState(null)
  const [deleteFor, setDeleteFor] = useState(null)
  const [reading, setReading] = useState(null) // the link whose titles are being read
  const [recognizing, setRecognizing] = useState(null) // { link, found }: the pop-up
  const navigate = useNavigate()
  const appNow = now()

  useEffect(() => setOffset(season.offset), [season.offset])

  const act = async (key, fn, okMsg) => {
    setBusy(key)
    try {
      const r = await fn()
      if (okMsg) toast({ variant: "success", title: okMsg })
      return r
    } catch (e) {
      toast({ variant: "error", title: t(`errors.${e.code || "unknown"}`, e.detail || {}) })
    } finally {
      setBusy(null)
    }
  }

  // read a link's titles, then open the pop-up on what was found
  const recognize = async (link) => {
    setReading(link.id)
    try {
      setRecognizing({ link, found: await getLinkSubgroup(link.id) })
    } catch (e) {
      toast({ variant: "error", title: t(`errors.${e.code || "unknown"}`, e.detail || {}) })
    } finally {
      setReading(null)
    }
  }

  const s = season.summary
  const moveLink = (link, dir) => {
    const ids = season.links.map((l) => l.id)
    const i = ids.indexOf(link.id)
    ;[ids[i], ids[i + dir]] = [ids[i + dir], ids[i]]
    act(`move-${link.id}`, async () => onSeason(await reorderSeasonLinks(season.id, ids)))
  }

  return (
    <div className="space-y-5 px-6 pt-5">
      <div className="flex flex-wrap items-center gap-3 rounded-lg border px-4 py-2.5" data-testid="schedule-line">
        <CalendarDays className="size-4 shrink-0 text-muted-foreground" />
        {season.schedule ? (
          <p className="min-w-0 flex-1 text-sm">
            <span className="font-medium">{season.schedule.nameZh}</span>
            <span className="text-muted-foreground">
              {season.schedule.weekday ? ` · ${t(`weekday.long.${season.schedule.weekday}`)}` : ""}
              {season.schedule.premiere ? ` · ${t("wall.premiere", { date: formatDate(season.schedule.premiere, language) })}` : ""}
            </span>
            <Badge variant="outline" className="ml-2 h-5 text-[10px]">{t("schedule.from", { site: t(`schedule.site.${season.schedule.site}`) })}</Badge>
          </p>
        ) : (
          <p className="min-w-0 flex-1 text-sm text-muted-foreground">{t("schedule.none")}</p>
        )}
        {season.premiere ? (
          <ScheduleSyncButton sync={(site) => syncSeasonSchedule(season.id, site)} onSynced={(r) => onSeason({ ...season, schedule: r.schedule })} />
        ) : null}
      </div>

      {s.attention ? <AttentionBanner attention={s.attention} season={season} onAddLink={() => setAdding(true)} /> : null}

      <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_22rem]">
        {/* RSS links */}
        <Card className="gap-4 py-5">
          <CardHeader className="px-5">
            <CardTitle className="flex items-center gap-2 text-base">
              <Rss className="size-4" />
              {t("links.title")}
            </CardTitle>
            <CardDescription>{t("links.desc")}</CardDescription>
            <CardAction className="flex gap-2">
              <Button
                variant="outline"
                size="sm"
                disabled={!season.links.length || busy === "check"}
                onClick={() => act("check", async () => onSeason(await checkSeasonNow(season.id)), t("links.checked"))}
              >
                <RefreshCw className={cn(busy === "check" && "animate-spin")} />
                {t("links.checkNow")}
              </Button>
              <Button size="sm" onClick={() => setAdding(true)} data-testid="add-link">
                <Plus />
                {t("links.add")}
              </Button>
            </CardAction>
          </CardHeader>
          <CardContent className="space-y-2 px-5">
            {season.links.length === 0 ? (
              <div className="rounded-lg border border-dashed p-6 text-center">
                <p className="text-sm font-medium">{t("links.empty")}</p>
                <p className="mt-1 text-xs text-muted-foreground">{t("links.emptyHint")}</p>
                <Button size="sm" className="mt-3" onClick={() => setAdding(true)}>
                  <Plus />
                  {t("links.findForMe")}
                </Button>
              </div>
            ) : (
              season.links.map((l, i) => (
                <div key={l.id} className={cn("rounded-lg border p-3", l.status === "error" && "border-red-300 bg-red-50/50 dark:bg-red-950/30")} data-testid={`link-${l.position}`}>
                  <div className="flex items-start gap-3">
                    <span className="mt-0.5 flex size-6 shrink-0 items-center justify-center rounded-md bg-primary text-xs font-bold text-primary-foreground tabular-nums">{l.position}</span>
                    <div className="min-w-0 flex-1 space-y-1.5">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-semibold">{l.group}</span>
                        {l.subgroupId == null ? (
                          <Button variant="outline" size="xs" disabled={reading === l.id} onClick={() => recognize(l)} data-testid={`recognize-${l.position}`}>
                            {reading === l.id ? <Loader2 className="animate-spin" /> : <Sparkles />}
                            {t(reading === l.id ? "links.recognize.reading" : "links.recognize.button")}
                          </Button>
                        ) : null}
                        {l.teamId ? <Badge variant="outline" className="h-5 text-[10px]">team {l.teamId}</Badge> : null}
                        <span className="text-xs text-muted-foreground">{t("links.keyword")}「{l.keyword}」</span>
                      </div>
                      <Mono className="block truncate text-[11px]">{l.url}</Mono>
                      <FilterText value={l.filter} className="block text-muted-foreground" />
                      {l.status === "error" ? (
                        <p className="flex items-center gap-1.5 text-xs font-medium text-red-700 dark:text-red-300">
                          <AlertTriangle className="size-3.5" />
                          {t(`errors.${l.error.code}`, l.error.detail || {})} · {t("links.lastTry", { ago: formatAgo(l.lastFetchedAt, appNow, t) })}
                        </p>
                      ) : (
                        <p className="text-xs text-muted-foreground">
                          {t("links.status", { ago: formatAgo(l.lastFetchedAt, appNow, t), items: l.itemCount, matched: l.matchedCount })}
                        </p>
                      )}
                    </div>
                    <div className="flex shrink-0 items-center gap-0.5">
                      <Button variant="ghost" size="icon-sm" disabled={i === 0} onClick={() => moveLink(l, -1)} aria-label={t("links.up")}><ArrowUp /></Button>
                      <Button variant="ghost" size="icon-sm" disabled={i === season.links.length - 1} onClick={() => moveLink(l, 1)} aria-label={t("links.down")}><ArrowDown /></Button>
                      <Button variant="ghost" size="icon-sm" onClick={() => setEditLink(l)} aria-label={t("common.edit")}><Pencil /></Button>
                      <Button variant="ghost" size="icon-sm" onClick={() => setRemoving(l)} aria-label={t("common.remove")}><Trash2 /></Button>
                    </div>
                  </div>
                </div>
              ))
            )}
            {season.links.length > 1 ? <p className="text-xs text-muted-foreground">{t("links.orderNote")}</p> : null}
          </CardContent>
        </Card>

        {/* Season settings */}
        <Card className="gap-4 py-5">
          <CardHeader className="px-5">
            <CardTitle className="text-base">{t("season.settings")}</CardTitle>
            <CardDescription>
              {t("season.progress", { owned: s.owned, aired: s.aired, total: s.total })}
              {s.nextEpisode ? ` · ${t("season.next", { n: s.nextEpisode.number, date: formatMonthDay(s.nextEpisode.airDate, language) })}` : ""}
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-5 px-5">
            <Progress value={(s.owned / s.total) * 100} className="h-2" />
            <div className="space-y-2">
              <Label className="text-xs text-muted-foreground">{t("mode.label")}</Label>
              <Tabs
                value={season.mode}
                onValueChange={(v) => act("mode", async () => onSeason(await updateSeason(season.id, { mode: v })), t(`mode.switched.${v}`))}
              >
                <TabsList className="w-full">
                  <TabsTrigger value="auto"><Zap />{t("mode.auto")}</TabsTrigger>
                  <TabsTrigger value="manual"><Hand />{t("mode.manual")}</TabsTrigger>
                </TabsList>
              </Tabs>
              <p className="text-xs text-muted-foreground">{t(`mode.${season.mode}Desc`)}</p>
            </div>
            <div className="space-y-2">
              <Label htmlFor="season-offset" className="text-xs text-muted-foreground">{t("finder.offset")}</Label>
              <div className="flex gap-2">
                <Input id="season-offset" type="number" value={offset} onChange={(e) => setOffset(e.target.value)} className="h-8" />
                <Button
                  variant="outline"
                  size="sm"
                  disabled={Number(offset) === season.offset || busy === "offset"}
                  onClick={() => act("offset", async () => onSeason(await updateSeason(season.id, { offset: Number(offset) || 0 })), t("season.offsetSaved"))}
                >
                  <Save />
                  {t("common.save")}
                </Button>
              </div>
              <p className="text-xs text-muted-foreground">{t("season.offsetHelp", { offset: Number(offset) || 0, rss: 1 + (Number(offset) || 0) })}</p>
            </div>
            <div className="space-y-2">
              <Label className="text-xs text-muted-foreground">{t("season.subtitles")}</Label>
              <Select
                value={season.subtitle}
                disabled={busy === "subtitle"}
                onValueChange={(v) => act("subtitle", async () => onSeason(await updateSeason(season.id, { subtitle: v })), t("season.subtitlesSaved", { kind: t(`episodes.subs.kind.${v}`) }))}
              >
                <SelectTrigger size="sm" className="h-8 w-full text-xs" data-testid="season-subtitle"><SelectValue /></SelectTrigger>
                <SelectContent>
                  {subtitleKinds(season.subtitleLanguages, season.subtitle).map((k) => (
                    <SelectItem key={k} value={k} className="text-xs">{t(`episodes.subs.kind.${k}`)}</SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <p className="text-xs text-muted-foreground">{t("season.subtitlesHint")}</p>
            </div>
          </CardContent>
        </Card>
      </div>

      {/* Episodes */}
      <Card className="gap-0 py-0">
        <CardHeader className="border-b px-5 py-4">
          <CardTitle className="text-base">{t("episodes.title")}</CardTitle>
          <CardDescription>{t("episodes.desc")}</CardDescription>
        </CardHeader>
        <CardContent className="px-0">
          <TooltipProvider>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="w-28 pl-5">{t("episodes.col.episode")}</TableHead>
                  <TableHead className="w-24">{t("episodes.col.aired")}</TableHead>
                  <TableHead className="w-40">{t("episodes.col.state")}</TableHead>
                  <TableHead>{t("episodes.col.release")}</TableHead>
                  <TableHead className="w-64">{t("episodes.col.subtitles")}</TableHead>
                  <TableHead className="w-40 pr-5 text-right">{t("episodes.col.actions")}</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {season.episodes.map((ep) => (
                  <EpisodeRow
                    key={ep.id}
                    ep={ep}
                    season={season}
                    busy={busy}
                    language={language}
                    onDownload={() => act(`dl-${ep.id}`, async () => onEpisode(await downloadEpisode(ep.id)), t("episodes.started", { n: ep.number }))}
                    onRetry={() => act(`dl-${ep.id}`, async () => onEpisode(await redownloadEpisode(ep.id)), t("episodes.started", { n: ep.number }))}
                    onRetryMedia={() => act(`dl-${ep.id}`, async () => onEpisode(await retryEpisodeMedia(ep.id)), t("media.retried", { n: ep.number }))}
                    onKeep={() => act(`dl-${ep.id}`, async () => onEpisode(await keepEpisodeFile(ep.id)), t("media.keepDone", { n: ep.number }))}
                    onSkip={(skip) => act(`skip-${ep.id}`, async () => onEpisode(await skipEpisode(ep.id, skip)))}
                    onSubtitle={(kind) =>
                      act(`sub-${ep.id}`, async () => onEpisode(await updateEpisode(ep.id, { subtitle: kind })),
                        ep.media ? t("episodes.subs.later", { n: ep.number })
                          : kind ? t("episodes.subs.saved", { n: ep.number, kind: t(`episodes.subs.kind.${kind}`) })
                          : t("episodes.subs.back", { n: ep.number }))}
                    onReleases={() => setReleasesFor(ep)}
                    onOverride={() => setOverrideFor(ep)}
                    onDelete={() => setDeleteFor(ep)}
                  />
                ))}
              </TableBody>
            </Table>
          </TooltipProvider>
        </CardContent>
      </Card>

      {season.packs?.length ? (
        <Card className="gap-3 py-5">
          <CardHeader className="px-5">
            <CardTitle className="flex items-center gap-2 text-base"><Package className="size-4" />{t("packs.title")}</CardTitle>
            <CardDescription>{t("packs.desc")}</CardDescription>
          </CardHeader>
          <CardContent className="space-y-2 px-5">
            {season.packs.map((p) => (
              <div key={p.id} className="flex items-center gap-3 rounded-lg border p-3 text-sm">
                <div className="min-w-0 flex-1">
                  <p className="truncate font-mono text-xs" title={p.title}>{p.title}</p>
                  <p className="mt-0.5 text-xs text-muted-foreground">{p.group} · {t("packs.range", { from: p.range[0], to: p.range[1] })} · {formatBytes(p.sizeBytes)} · {formatDate(p.pubDate, language)}</p>
                </div>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={busy === `pack-${p.id}`}
                  data-testid={`pack-use-${p.id}`}
                  onClick={async () => {
                    setBusy(`pack-${p.id}`)
                    try {
                      const c = await addCollection({ releaseId: p.id })
                      navigate(`/collections/${c.id}`)
                    } catch (e) {
                      if (e.code === "collection_exists") navigate(`/collections/${e.detail.id}`)
                      else toast({ variant: "error", title: t(`errors.${e.code || "unknown"}`, e.detail || {}) })
                    } finally {
                      setBusy(null)
                    }
                  }}
                >
                  {busy === `pack-${p.id}` ? <Loader2 className="animate-spin" /> : <Package />}
                  {t("packs.useAsCollection")}
                </Button>
              </div>
            ))}
          </CardContent>
        </Card>
      ) : null}

      <AddLinkDialog
        open={adding}
        onOpenChange={setAdding}
        anime={anime}
        season={season}
        onAdded={(next) => {
          onSeason(next)
          setAdding(false)
          toast({ variant: "success", title: t("links.added") })
          // a group not on your list: the pop-up opens by itself on the new link
          const added = next.links.reduce((a, l) => (l.position > a.position ? l : a), next.links[0])
          if (added && added.subgroupId == null) recognize(added)
        }}
      />
      <EditLinkDialog link={editLink} onOpenChange={(o) => !o && setEditLink(null)} onSaved={(next) => { onSeason(next); setEditLink(null) }} />
      <ConfirmDialog
        open={!!removing}
        onOpenChange={(o) => !o && setRemoving(null)}
        title={t("links.removeTitle", { group: removing?.group })}
        description={t("links.removeDesc")}
        confirmLabel={t("common.remove")}
        destructive
        onConfirm={async () => onSeason(await removeSeasonLink(removing.id))}
      />
      <RecognizeSubgroupDialog
        link={recognizing?.link}
        found={recognizing?.found}
        onOpenChange={(o) => !o && setRecognizing(null)}
        onSaved={(next) => {
          const link = next.links.find((l) => l.id === recognizing.link.id)
          onSeason(next)
          setRecognizing(null)
          toast({ variant: "success", title: t("links.recognize.saved", { n: link.position, name: link.group }) })
        }}
      />
      <ReleasesDialog episode={releasesFor} seasonNumber={season.number} open={!!releasesFor} onOpenChange={(o) => !o && setReleasesFor(null)}
        onChanged={(ep) => { onEpisode(ep); toast({ variant: "success", title: t("releases.switched", { n: ep.number }) }) }} />
      <OverrideDialog episode={overrideFor} seasonNumber={season.number} open={!!overrideFor} onOpenChange={(o) => !o && setOverrideFor(null)}
        onChanged={(ep) => { onEpisode(ep); toast({ variant: "success", title: t("override.done", { n: ep.number }) }) }} />
      <ConfirmDialog
        open={!!deleteFor}
        onOpenChange={(o) => !o && setDeleteFor(null)}
        title={t("episodes.deleteTitle", { n: deleteFor?.number })}
        description={t("episodes.deleteDesc", { path: deleteFor?.file?.path || "" })}
        confirmLabel={t("episodes.deleteConfirm")}
        destructive
        onConfirm={async () => {
          try {
            onEpisode(await deleteEpisodeFile(deleteFor.id))
            toast({ title: t("episodes.deleted", { n: deleteFor.number }) })
          } catch (e) {
            toast({ variant: "error", title: t(`errors.${e.code}`, e.detail || {}) })
          }
        }}
      />
    </div>
  )
}

/** A season TheTVDB lists that nobody tracks: what it is, where its files would go, and Track, which tracks it at once
 * with no link; Add link and Backfill are on the page it then shows. */
function UntrackedPanel({ anime, season, language, onTracked }) {
  const { t } = useT()
  const toast = useToast()
  const [saving, setSaving] = useState(false)
  const track = async () => {
    setSaving(true)
    try {
      await trackAnime({ tmdbId: anime.tmdbId, tvdbId: anime.tvdbId, seasonNumber: season.number })
      await onTracked()
    } catch (e) {
      toast({ variant: "error", title: t(`errors.${e.code || "unknown"}`, e.detail || {}) })
    } finally {
      setSaving(false)
    }
  }
  return (
    <div className="px-6 pt-5" data-testid="untracked-panel">
      <div className="flex flex-col items-center rounded-xl border border-dashed bg-muted/20 px-6 py-10 text-center">
        <span className="flex size-11 items-center justify-center rounded-full bg-muted text-muted-foreground">
          <CircleDashed className="size-5" />
        </span>
        <h2 className="mt-3 text-base font-semibold">{t("anime.untrackedTitle", { n: season.number })}</h2>
        <p className="mt-1 max-w-lg text-sm text-muted-foreground">
          {season.premiere
            ? t("anime.untrackedDesc", { eps: season.episodeCount, date: formatDate(season.premiere, language) })
            : t("anime.untrackedDescNoDate", { eps: season.episodeCount })}
        </p>
        <div className="mt-4 flex flex-wrap justify-center gap-x-5 gap-y-1.5 text-xs text-muted-foreground">
          <span className="tabular-nums">{t("anime.episodes", { n: season.episodeCount })}</span>
          <span className="flex items-center gap-1.5">
            <CalendarDays className="size-3.5" />
            {season.premiere ? t("anime.starts", { date: formatDate(season.premiere, language) }) : t("anime.noDate")}
          </span>
          <span className="flex min-w-0 items-center gap-1.5">
            <FolderOpen className="size-3.5 shrink-0" />
            <span className="break-all font-mono">{anime.folder}/Season {pad2(season.number)}</span>
          </span>
        </div>
        <Button className="mt-5" onClick={track} disabled={saving} data-testid="track-season">
          {saving ? <Loader2 className="animate-spin" /> : <Plus />}
          {t("anime.trackSeason", { n: season.number })}
        </Button>
      </div>
    </div>
  )
}

function AttentionBanner({ attention, onAddLink }) {
  const { t } = useT()
  return (
    <div className="flex flex-wrap items-center gap-3 rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-900 dark:bg-amber-950 dark:text-amber-100" data-testid="attention">
      <AlertTriangle className="size-4 shrink-0" />
      <div className="min-w-0 flex-1">
        <p className="font-medium">{t(`attention.${attention.code}`, attention.detail || {})}</p>
        <p className="text-xs text-amber-800 dark:text-amber-200">{t(`attentionHelp.${attention.code}`, attention.detail || {})}</p>
      </div>
      {attention.code === "no_link" || attention.code === "no_match" ? (
        <Button size="sm" variant="outline" className="border-amber-400 bg-transparent" onClick={onAddLink}>
          <Plus />
          {t("links.add")}
        </Button>
      ) : null}
    </div>
  )
}

/** What happens to this episode's file after it downloads, until the check has run (then MediaLine says what it did). */
/** One episode's subtitles: follow the season, or its own pick from what the title (before download) or the file (after) has. */
function EpisodeSubtitle({ ep, season, busy, onPick }) {
  const { t } = useT()
  if (["skipped", "removed"].includes(ep.state)) return <span className="text-xs text-muted-foreground">—</span>
  const found = ep.subtitlesFound
  return (
    <div className="space-y-1">
      <Select value={ep.subtitle ?? "__season"} onValueChange={(v) => onPick(v === "__season" ? null : v)} disabled={busy === `sub-${ep.id}`}>
        <SelectTrigger size="sm" className={cn("h-7 w-full text-xs", ep.subtitle && "border-sky-400 dark:border-sky-700")} data-testid={`ep-sub-${ep.number}`}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent className="max-h-80">
          <SelectGroup>
            {found ? <SelectLabel className="text-[11px]">{found.from === "file" ? t("episodes.subs.fromFile") : t("episodes.subs.fromTitle", { hint: found.hint })}</SelectLabel> : null}
            <SelectItem value="__season" className="text-xs">
              <span className="text-muted-foreground">{t("episodes.subs.season")}</span>
              {t(`episodes.subs.kind.${season.subtitle}`)}
            </SelectItem>
            {subtitleKinds(found?.languages || season.subtitleLanguages, ep.subtitle).map((k) => (
              <SelectItem key={k} value={k} className="text-xs">{t(`episodes.subs.kind.${k}`)}</SelectItem>
            ))}
          </SelectGroup>
        </SelectContent>
      </Select>
      {ep.subtitle ? (
        <button className="text-[11px] text-sky-700 hover:underline dark:text-sky-300" onClick={() => onPick(null)} data-testid={`ep-sub-reset-${ep.number}`}>
          {t("episodes.subs.reset")}
        </button>
      ) : null}
    </div>
  )
}

function EpisodeRow({ ep, season, busy, language, onDownload, onRetry, onRetryMedia, onKeep, onSkip, onSubtitle, onReleases, onOverride, onDelete }) {
  const { t } = useT()
  const rel = ep.release
  const SourceIcon = rel ? SOURCE_ICON[rel.source] || Rss : null
  const muted = ep.state === "not_aired" || ep.state === "skipped" || ep.state === "removed"
  const pending = busy === `dl-${ep.id}`
  const primary = (() => {
    if (ep.state === "available") return { label: t("episodes.download"), icon: Download, fn: onDownload }
    if (ep.state === "needs_review") return { label: t("media.keep"), icon: Check, fn: onKeep, outline: true }
    if (ep.state === "failed" && ep.media?.error) return { label: t("common.retry"), icon: RotateCcw, fn: onRetryMedia }
    if (ep.state === "failed") return { label: t("common.retry"), icon: RotateCcw, fn: onRetry }
    if (ep.state === "removed") return { label: t("episodes.redownload"), icon: RotateCcw, fn: onRetry }
    if (ep.state === "wanted") return { label: t("episodes.override"), icon: Link2, fn: onOverride, outline: true }
    return null
  })()

  return (
    <TableRow className={cn(muted && "text-muted-foreground")} data-testid={`ep-${ep.number}`}>
      <TableCell className="pl-5 align-top">
        <div className="font-medium text-foreground">{t("common.episodeN", { n: ep.number })}</div>
        <div className="text-[11px] tabular-nums text-muted-foreground">
          S{pad2(season.number)}E{pad2(ep.number)}{season.offset ? ` · RSS ${pad2(ep.rssNumber)}` : ""}
        </div>
      </TableCell>
      <TableCell className="align-top text-xs tabular-nums">{formatMonthDay(ep.airDate, language)}</TableCell>
      <TableCell className="align-top">
        <EpisodeStateBadge state={ep.state} progress={ep.state === "converting" ? ep.media?.progress : ep.progress} />
        {ep.state === "downloading" ? (
          <div className="mt-1.5 w-32 space-y-0.5">
            <Progress value={ep.progress * 100} className="h-1.5" />
            <p className="text-[11px] tabular-nums text-muted-foreground">{formatRate(ep.downRate)}</p>
          </div>
        ) : null}
        {ep.state === "failed" && ep.error ? <p className="mt-1 max-w-48 text-[11px] whitespace-normal text-red-600">{t(`errors.${ep.error.code}`, ep.error.detail || {})}</p> : null}
      </TableCell>
      <TableCell className="max-w-0 align-top">
        {rel ? (
          <div className="min-w-0">
            <div className="flex items-center gap-1.5 text-xs">
              <SourceIcon className="size-3 shrink-0" />
              <span className="font-medium text-foreground">{rel.group}</span>
              {rel.collectionId ? (
                <Link to={`/collections/${rel.collectionId}`} className="text-muted-foreground underline-offset-2 hover:text-foreground hover:underline">
                  {t("collections.one")}
                </Link>
              ) : null}
              {ep.alternativesCount ? (
                <button className="text-muted-foreground underline-offset-2 hover:text-foreground hover:underline" onClick={onReleases}>
                  {t("episodes.alternatives", { n: ep.alternativesCount })}
                </button>
              ) : null}
              {ep.history?.length ? (
                <Tooltip>
                  <TooltipTrigger asChild>
                    <History className="size-3.5 text-muted-foreground" />
                  </TooltipTrigger>
                  <TooltipContent className="max-w-sm">
                    {ep.history.map((h, i) => (
                      <p key={i}>{t(`history.${h.kind}`)}：{h.detail}</p>
                    ))}
                  </TooltipContent>
                </Tooltip>
              ) : null}
            </div>
            <p className="truncate font-mono text-[11px] text-muted-foreground" title={rel.title}>{rel.title}</p>
            {ep.file && ep.state === "in_library" ? (
              <p className="truncate text-[11px] text-muted-foreground" title={ep.file.path}>{formatBytes(ep.file.sizeBytes)} · {ep.file.path.split("/").pop()}</p>
            ) : null}
            <MediaLine media={ep.media} state={ep.state} />
          </div>
        ) : ep.state === "not_aired" ? (
          <span className="text-xs">—</span>
        ) : (
          <span className="text-xs text-muted-foreground">{t("episodes.noRelease")}</span>
        )}
      </TableCell>
      <TableCell className="align-top">
        <EpisodeSubtitle ep={ep} season={season} busy={busy} onPick={onSubtitle} />
      </TableCell>
      <TableCell className="pr-5 text-right align-top">
        <div className="flex items-center justify-end gap-1">
          {primary ? (
            <Button size="xs" variant={primary.outline ? "outline" : "default"} onClick={primary.fn} disabled={pending}>
              {pending ? <Loader2 className="animate-spin" /> : <primary.icon />}
              {primary.label}
            </Button>
          ) : null}
          {ep.state !== "not_aired" ? (
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button variant="ghost" size="icon-xs" aria-label={t("episodes.more")} data-testid={`ep-menu-${ep.number}`}>
                  <MoreHorizontal />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="w-60">
                {(
                  <>
                    {ep.state === "needs_review" ? (
                      <DropdownMenuItem onSelect={onKeep}><Check />{t("media.keep")}</DropdownMenuItem>
                    ) : null}
                    {ep.release && !["downloading", "in_library", "needs_review", "checking", "waiting_convert", "converting", "importing"].includes(ep.state) ? (
                      <DropdownMenuItem onSelect={onDownload}><Download />{t("episodes.downloadThis")}</DropdownMenuItem>
                    ) : null}
                    <DropdownMenuItem onSelect={onReleases}><RefreshCw />{t("episodes.switchRelease")}</DropdownMenuItem>
                    <DropdownMenuItem onSelect={onOverride}><Link2 />{t("episodes.overrideMenu")}</DropdownMenuItem>
                    <DropdownMenuSeparator />
                    {ep.state === "skipped" ? (
                      <DropdownMenuItem onSelect={() => onSkip(false)}><RotateCcw />{t("episodes.unskip")}</DropdownMenuItem>
                    ) : ep.state !== "in_library" ? (
                      <DropdownMenuItem onSelect={() => onSkip(true)}><Ban />{t("episodes.skip")}</DropdownMenuItem>
                    ) : null}
                    {ep.state === "removed" || ep.state === "failed" ? (
                      <DropdownMenuItem onSelect={onRetry}><RotateCcw />{t("episodes.redownload")}</DropdownMenuItem>
                    ) : null}
                    {ep.state === "in_library" || ep.state === "unknown" ? (
                      <DropdownMenuItem variant="destructive" onSelect={onDelete}><Trash2 />{t("episodes.deleteFile")}</DropdownMenuItem>
                    ) : null}
                  </>
                )}
              </DropdownMenuContent>
            </DropdownMenu>
          ) : null}
        </div>
      </TableCell>
    </TableRow>
  )
}

function AddLinkDialog({ open, onOpenChange, anime, season, onAdded }) {
  const { t, title } = useT()
  const [value, setValue] = useState({ primary: null, filter: "", offset: season.offset, subtitle: season.subtitle })
  const [saving, setSaving] = useState(false)
  const previous = anime.seasons.filter((s) => s.number < season.number).reduce((n, s) => n + s.episodeCount, 0)
  const query = useMemo(
    () => ({
      tmdbId: anime.tmdbId,
      tvdbId: anime.tvdbId,
      nameZh: anime.nameZh + (season.number > 1 ? ` 第${"一二三四五六"[season.number - 1]}季` : ""),
      nameOriginal: anime.nameOriginal,
      seasonNumber: season.number,
      episodeCount: season.episodeCount,
      premiere: season.premiere,
      previousSeasonEpisodes: previous,
    }),
    [anime, season, previous],
  )
  const save = async () => {
    setSaving(true)
    try {
      let next = await addSeasonLink(season.id, { ...value.primary.link, filter: value.filter })
      const subtitle = value.primary.subtitleSource === "track" ? value.subtitle || "track:zh-Hant" : season.subtitle
      if (subtitle !== season.subtitle) next = await updateSeason(season.id, { subtitle })
      if (Number(value.offset) !== season.offset) next = await updateSeason(season.id, { offset: Number(value.offset) || 0 })
      onAdded(next)
    } finally {
      setSaving(false)
    }
  }
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="flex max-h-[90vh] flex-col sm:max-w-3xl">
        <DialogHeader>
          <DialogTitle>{t("links.addTitle", { name: title(anime), n: season.number })}</DialogTitle>
          <DialogDescription>{season.links.length ? t("links.addDescMore", { n: season.links.length + 1 }) : t("links.addDesc")}</DialogDescription>
        </DialogHeader>
        <div className="-mx-6 flex-1 overflow-y-auto px-6">
          {open ? <ReleaseFinder query={query} value={value} onChange={setValue} /> : null}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>{t("common.cancel")}</Button>
          <Button onClick={save} disabled={!value.primary || saving} data-testid="add-link-submit">
            {saving ? <Loader2 className="animate-spin" /> : <Plus />}
            {t("links.addAs", { n: season.links.length + 1 })}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function EditLinkDialog({ link, onOpenChange, onSaved }) {
  const { t } = useT()
  const [url, setUrl] = useState("")
  const [filter, setFilter] = useState("")
  const [saving, setSaving] = useState(false)
  useEffect(() => {
    if (link) {
      setUrl(link.url)
      setFilter(link.filter)
    }
  }, [link])
  const invalid = filter && !filter.includes(":ep:")
  return (
    <Dialog open={!!link} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{t("links.editTitle", { n: link?.position, group: link?.group })}</DialogTitle>
          <DialogDescription>{t("links.editDesc")}</DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          <div className="space-y-1.5">
            <Label htmlFor="edit-url">{t("finder.url")}</Label>
            <Input id="edit-url" value={url} onChange={(e) => setUrl(e.target.value)} className="font-mono text-xs" />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="edit-filter">{t("finder.filter")}</Label>
            <Input id="edit-filter" value={filter} onChange={(e) => setFilter(e.target.value)} className="font-mono text-xs" aria-invalid={invalid || undefined} />
            {invalid ? <p className="text-xs text-red-600">{t("errors.filter_missing_ep")}</p> : <div className="rounded bg-muted px-2 py-1"><FilterText value={filter} /></div>}
            <p className="text-xs text-muted-foreground">{t("links.syntax")}</p>
          </div>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>{t("common.cancel")}</Button>
          <Button
            disabled={invalid || saving}
            onClick={async () => {
              setSaving(true)
              try {
                onSaved(await updateSeasonLink(link.id, { url, filter }))
              } finally {
                setSaving(false)
              }
            }}
          >
            {saving ? <Loader2 className="animate-spin" /> : <Save />}
            {t("common.save")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function RenameDialog({ open, onOpenChange, anime, onSaved }) {
  const { t } = useT()
  const [name, setName] = useState(anime.nameZh)
  const [saving, setSaving] = useState(false)
  useEffect(() => setName(anime.nameZh), [anime.nameZh, open])
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{t("anime.rename")}</DialogTitle>
          <DialogDescription>{t("anime.renameDesc")}</DialogDescription>
        </DialogHeader>
        <Input value={name} onChange={(e) => setName(e.target.value)} />
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>{t("common.cancel")}</Button>
          <Button
            disabled={!name.trim() || saving}
            onClick={async () => {
              setSaving(true)
              try {
                await updateAnime(anime.id, { nameZh: name.trim() })
                onSaved(name.trim())
                onOpenChange(false)
              } finally {
                setSaving(false)
              }
            }}
          >
            {t("common.save")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function DetailSkeleton() {
  return (
    <div className="space-y-6 p-6">
      <div className="flex gap-6">
        <Skeleton className="aspect-[2/3] w-40 rounded-lg" />
        <div className="flex-1 space-y-3">
          <Skeleton className="h-8 w-2/3" />
          <Skeleton className="h-4 w-1/3" />
          <Skeleton className="h-16 w-full max-w-2xl" />
        </div>
      </div>
      <Skeleton className="h-40 w-full" />
      <Skeleton className="h-80 w-full" />
    </div>
  )
}
