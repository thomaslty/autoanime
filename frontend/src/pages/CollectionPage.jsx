import { useRef, useState } from "react"
import { Link, useNavigate, useParams } from "react-router"
import {
  AlertCircle, ArrowLeft, AudioLines, Bot, CheckCircle2, ChevronDown, CircleDashed, ExternalLink, FileArchive, Film, FolderTree,
  Loader2, Play, Trash2, Type, WandSparkles,
} from "lucide-react"
import { Button } from "@/components/ui/button"
import { Badge } from "@/components/ui/badge"
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Checkbox } from "@/components/ui/checkbox"
import { Progress } from "@/components/ui/progress"
import { Skeleton } from "@/components/ui/skeleton"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from "@/components/ui/alert-dialog"
import {
  getCollection, keepCollectionFile, now, removeCollection, repickCollectionFile, retryCollectionFile, startCollection, updateCollection,
} from "@/api/client"
import { useApi, useEvents } from "@/hooks/useApi"
import { useT } from "@/i18n"
import { DecisionBadge, ErrorState, PosterArt, ZhconvertCredit, useToast } from "@/components/common"
import { videoLabel } from "@/components/anime/MediaLine"
import { CollectionStateBadge } from "@/components/anime/BackfillDialog"
import { kindOf } from "@/components/collection/parts"
import { VariantTable } from "@/components/collection/VariantTable"
import { formatAgo, formatBytes, formatDateTime, formatEta, formatRate } from "@/lib/format"
import { cn } from "@/lib/utils"

const AUDIO = { aac: "AAC", flac: "FLAC", opus: "Opus" }

export function CollectionPage() {
  const { id } = useParams()
  const { t, title, language } = useT()
  const toast = useToast()
  const navigate = useNavigate()
  const { data: c, error, loading, reload, setData } = useApi(() => getCollection(id), [id])
  const [busy, setBusy] = useState(null)
  const [removing, setRemoving] = useState(false)
  // Back to the page before (the Backfill list, the show's page), or the show's page on a fresh load. Once: Remove here also
  // comes in as collection.removed, and going back twice would skip that page.
  const left = useRef(null)
  const goBack = () => {
    if (left.current === id) return
    left.current = id
    if (window.history.state?.idx > 0) navigate(-1)
    else navigate(c?.anime.animeId ? `/anime/${c.anime.animeId}` : "/")
  }
  useEvents((e) => {
    if (e.type === "collection.updated" && String(e.payload.id) === String(id)) setData(e.payload)
    if (e.type === "collection.removed" && String(e.payload.id) === String(id)) goBack()
  })

  const act = async (key, fn, okMsg) => {
    setBusy(key)
    try {
      const r = await fn()
      if (r && r.id) setData(r)
      if (okMsg) toast({ variant: "success", title: okMsg })
      return r
    } catch (e) {
      toast({ variant: "error", title: t(`errors.${e.code || "unknown"}`, e.detail || {}) })
    } finally {
      setBusy(null)
    }
  }

  if (loading && !c) return <CollectionSkeleton />
  if (error) return <ErrorState error={error} onRetry={reload} />
  if (!c) return null

  const ready = c.state === "ready"
  const preparing = c.state === "reading" || c.state === "analysing"
  const importing = c.files.filter((f) => f.action !== "skip" && f.action !== "skip_have")
  const canStart = ready && !c.unresolved && !c.conflicts && importing.length > 0
  // What the page can change: the quick setting, the suggestion, one episode, several episodes, and the fixes after a failed check.
  const actions = {
    quick: (kind) => act("quick", () => updateCollection(c.id, { quick: { subtitle: kind } })),
    useSuggestion: () => act("suggestion", () => updateCollection(c.id, { useSuggestion: true })),
    replace: (v) => act("replace", () => updateCollection(c.id, { replaceExisting: v })),
    file: (f, patch) => act(`sub-${f.id}`, () => updateCollection(c.id, { files: [{ id: f.id, ...patch }] })),
    bulk: (ids, patch) => {
      const files = c.files.filter((f) => ids.includes(f.id))
      const rows = patch.kind
        ? files.map((f) => ({ id: f.id, subtitle: patch.kind === "__follow" ? null : f.options.find((o) => kindOf(o) === patch.kind)?.id ?? null }))
        : files.map((f) => ({ id: f.id, ...patch }))
      return act("bulk", () => updateCollection(c.id, { files: rows }))
    },
    redo: (f) => act(`fix-${f.id}`, () => retryCollectionFile(c.id, f.id), t("media.retried", { n: f.episode })),
    repick: (f, optionId) => act(`fix-${f.id}`, () => repickCollectionFile(c.id, f.id, optionId), t("media.retried", { n: f.episode })),
    keep: (f) => act(`fix-${f.id}`, () => keepCollectionFile(c.id, f.id), t("media.keepDone", { n: f.episode })),
  }
  const anyHave = c.files.some((f) => f.have)
  const aiOff = !c.aiReadsFolders

  return (
    <div>
      {/* Header */}
      <div className="border-b bg-gradient-to-b from-muted/60 to-background px-6 pb-5 pt-4">
        <button onClick={goBack} className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground" data-testid="collection-back">
          <ArrowLeft className="size-4" />
          {t("collections.back")}
        </button>
        <div className="mt-4 flex gap-5">
          <PosterArt hue={c.anime.hue} title={title(c.anime)} className="w-24 shrink-0 rounded-lg shadow-md sm:w-28" />
          <div className="min-w-0 flex-1 space-y-2">
            <div className="flex flex-wrap items-start gap-2">
              <h1 className="min-w-0 text-2xl font-bold leading-tight tracking-tight" data-testid="collection-title">{title(c.anime)}</h1>
              <CollectionStateBadge state={c.state} className="mt-1" />
            </div>
            <p className="break-all font-mono text-xs text-muted-foreground">{c.title}</p>
            <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
              <Badge variant="outline">{c.team}</Badge>
              <Badge variant="outline">{t(`collections.layout.${c.layout}`)}</Badge>
              {c.sourceUrl ? (
                <Badge variant="outline" asChild>
                  <a href={c.sourceUrl} target="_blank" rel="noreferrer">{t("collections.source")}<ExternalLink /></a>
                </Badge>
              ) : null}
              <span>{t("collections.skippedCount", { files: c.totalFiles, size: formatBytes(c.totalBytes) })}</span>
              <span>· {formatAgo(c.addedAt, now(), t)}</span>
            </div>
          </div>
          {!preparing ? (
            <Button variant="outline" size="sm" className="shrink-0 self-start" onClick={() => setRemoving(true)} data-testid="collection-remove">
              <Trash2 />
              <span className="hidden sm:inline">{t("collections.remove")}</span>
            </Button>
          ) : null}
        </div>
      </div>

      <div className="space-y-5 px-6 pt-5">
        {preparing ? <PreparingCard c={c} onRemove={() => setRemoving(true)} /> : null}

        {!preparing && !ready ? <ProgressCard c={c} language={language} /> : null}

        {!preparing ? (
          <>
            {aiOff && ready ? (
              <p className="flex items-center gap-2 rounded-lg border border-amber-300 bg-amber-50 px-4 py-2.5 text-sm text-amber-900 dark:bg-amber-950 dark:text-amber-100">
                <AlertCircle className="size-4 shrink-0" />
                {t("collections.aiOff")}
              </p>
            ) : null}
            <div className="grid gap-5 xl:grid-cols-2 xl:items-start">
              <ShowCard c={c} />
              <FoundCard c={c} />
            </div>
            <VariantTable c={c} busy={busy} anyHave={anyHave} actions={actions} />
            {c.helpers.length ? (
              <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
                <FileArchive className="size-3.5" />
                {c.helpers.map((h) => t("collections.helpers", { name: h.path.split("/").pop(), size: formatBytes(h.sizeBytes) })).join(" · ")}
              </p>
            ) : null}
            <SkippedCard c={c} />
            <p className="pb-6 text-xs text-muted-foreground"><ZhconvertCredit /></p>
          </>
        ) : null}
      </div>

      {ready ? (
        <div className="sticky bottom-0 z-30 border-t bg-background/95 backdrop-blur supports-[backdrop-filter]:bg-background/85" data-testid="collection-footer">
          <div className="flex flex-wrap items-center gap-3 px-6 py-3">
            <div className="min-w-0 flex-1 text-sm">
              {importing.length ? (
                <p className="font-medium tabular-nums">{t("collections.footer", { files: c.pickedFiles, size: formatBytes(c.pickedBytes), total: formatBytes(c.totalBytes) })}</p>
              ) : (
                <p className="text-muted-foreground">{t("collections.nothing")}</p>
              )}
              {c.unresolved ? <p className="text-xs text-amber-700 dark:text-amber-300">{t("collections.unresolvedFooter", { n: c.unresolved })}</p> : null}
              {c.conflicts ? <p className="text-xs text-red-600">{t("errors.collection_conflicts")}</p> : null}
            </div>
            <Button
              size="lg"
              disabled={!canStart || busy === "start"}
              onClick={() => act("start", () => startCollection(c.id), t("collections.started"))}
              data-testid="collection-start"
            >
              {busy === "start" ? <Loader2 className="animate-spin" /> : <Play />}
              {t("collections.start")}
            </Button>
          </div>
        </div>
      ) : null}

      <RemoveDialog
        open={removing}
        onOpenChange={setRemoving}
        onConfirm={async (deleteData) => {
          await removeCollection(c.id, deleteData)
          toast({ title: t("collections.removed") })
          goBack()
        }}
      />
    </div>
  )
}

/* ---------------- Getting the file list, then the AI reading it ---------------- */

function PreparingCard({ c, onRemove }) {
  const { t } = useT()
  const steps = [...(c.sourceUrl ? ["dmhy_page"] : []), "peers", "probe", "ai"]
  const at = steps.indexOf(c.step)
  return (
    <Card className="py-5" data-testid="collection-preparing">
      <CardContent className="space-y-3 px-5">
        {steps.map((s, i) => {
          const done = i < at
          const now_ = i === at
          return (
            <div key={s} className={cn("flex items-center gap-3 text-sm", !done && !now_ && "text-muted-foreground")}>
              {done ? (
                <CheckCircle2 className="size-4 text-emerald-600" />
              ) : now_ && c.error ? (
                <AlertCircle className="size-4 text-red-600" />
              ) : now_ ? (
                <Loader2 className={cn("size-4 animate-spin", s === "ai" && "text-violet-600")} />
              ) : (
                <CircleDashed className="size-4" />
              )}
              <span className={cn(now_ && "font-medium")}>{t(`collections.steps.${s === "ai" && !c.aiReadsFolders ? "aiOff" : s}`)}</span>
            </div>
          )
        })}
        {c.error ? (
          <div className="flex flex-wrap items-center gap-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800 dark:border-red-900 dark:bg-red-950 dark:text-red-200" data-testid="collection-preparing-error">
            <span className="min-w-0 flex-1">{t(`errors.${c.error.code}`, c.error.detail || {})}</span>
            <Button size="sm" variant="outline" onClick={onRemove}><Trash2 />{t("collections.remove")}</Button>
          </div>
        ) : null}
      </CardContent>
    </Card>
  )
}

/* ---------------- Once started: the whole collection's progress ---------------- */

function ProgressCard({ c, language }) {
  const { t } = useT()
  const done = c.state === "done"
  const tor = c.torrent
  return (
    <Card className={cn("gap-3 py-5", done && "border-emerald-300 dark:border-emerald-900")} data-testid="collection-progress">
      <CardContent className="space-y-3 px-5">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <p className="text-sm font-semibold">{t("collections.progress")}</p>
          <p className="text-sm tabular-nums text-muted-foreground">{t("collections.inLibrary", { n: c.counts.inLibrary, total: c.counts.episodes })}</p>
        </div>
        <Progress value={c.progress * 100} className={cn("h-2.5", done ? "[&>div]:bg-emerald-500" : "[&>div]:bg-violet-500")} />
        {done ? (
          <div className="flex flex-wrap items-center gap-3">
            <p className="flex min-w-0 flex-1 items-center gap-1.5 text-sm text-emerald-800 dark:text-emerald-300">
              <CheckCircle2 className="size-4 shrink-0" />
              {t("collections.doneAt", { at: formatDateTime(c.finishedAt, language), n: c.counts.inLibrary })}
            </p>
            {c.anime.animeId ? (
              <Button asChild size="sm" variant="outline"><Link to={`/anime/${c.anime.animeId}?season=${c.anime.season}`}>{t("collections.openAnime")}</Link></Button>
            ) : null}
          </div>
        ) : (
          <div className="flex flex-wrap gap-x-5 gap-y-1 text-xs tabular-nums text-muted-foreground">
            {tor ? (
              tor.state === "downloading" || tor.state === "metadata" ? (
                <span>{t("collections.torrent", { pct: Math.floor(tor.progress * 100), rate: formatRate(tor.downRate), eta: formatEta(tor.etaSeconds, t) })}</span>
              ) : (
                <span>{t("collections.seeding")}</span>
              )
            ) : null}
            {c.counts.converting ? <span className="text-violet-700 dark:text-violet-300">{t("episodeState.converting")} {c.counts.converting}</span> : null}
            {c.counts.waitingConvert ? <span>{t("episodeState.waiting_convert")} {c.counts.waitingConvert}</span> : null}
            {c.counts.downloading ? <span>{t("episodeState.downloading")} {c.counts.downloading}</span> : null}
            {c.counts.checkFailed ? <span className="font-medium text-amber-700 dark:text-amber-300">{t("collections.fileState.check_failed")} {c.counts.checkFailed}</span> : null}
            {c.counts.failed ? <span className="font-medium text-red-600">{t("collections.fileState.failed")} {c.counts.failed}</span> : null}
          </div>
        )}
      </CardContent>
    </Card>
  )
}

/* ---------------- Which show ---------------- */

function ShowCard({ c }) {
  const { t, title } = useT()
  const a = c.anime
  return (
    <Card className="gap-3 py-5" data-testid="collection-show">
      <CardHeader className="px-5">
        <CardTitle className="text-base">{t("collections.show")}</CardTitle>
        <CardAction><DecisionBadge decidedBy={c.match.decidedBy} confidence={c.match.confidence} /></CardAction>
      </CardHeader>
      <CardContent className="space-y-3 px-5">
        <div className="flex gap-3">
          <PosterArt hue={a.hue} title={title(a)} className="w-12 shrink-0 self-start rounded" />
          <div className="min-w-0 space-y-0.5">
            <p className="font-semibold leading-snug">{title(a)}</p>
            <p className="text-xs text-muted-foreground">{a.nameOriginal}{a.nameEn ? ` · ${a.nameEn}` : ""}</p>
            <p className="text-xs tabular-nums text-muted-foreground">
              {a.year} · TMDB {a.tmdbId} · TheTVDB {a.tvdbId} · {t("common.seasonN", { n: a.season })}
            </p>
          </div>
        </div>
        {c.match.note ? <AiNote text={c.match.note} /> : null}
        <p className="text-xs text-muted-foreground">
          {a.inLibrary ? t("collections.inLibraryNote", { season: a.season, owned: a.owned, total: c.seasonEpisodes }) : t("collections.notInLibraryNote")}
        </p>
      </CardContent>
    </Card>
  )
}

/* ---------------- What the AI (or code) found inside ---------------- */

function FoundCard({ c }) {
  const { t } = useT()
  // null when the start and the middle could not be read, like an .mp4 whose index sits at the end: read once it is downloaded
  const needsVideo = !!c.video && !(c.video.codec === "h264" && c.video.bitDepth === 8)
  const rows = [
    {
      icon: Film, label: t("collections.video"),
      value: !c.video ? t("collections.readAfterDownload") : needsVideo ? t("collections.videoNeeds", { from: videoLabel(c.video) }) : t("collections.videoOk"), warn: needsVideo,
    },
    { icon: AudioLines, label: t("collections.audio"), value: !c.audio ? t("collections.readAfterDownload") : c.audio === "aac" ? t("collections.audioOk") : t("collections.audioToAac", { from: AUDIO[c.audio] || c.audio }) },
    ...(c.layout === "burned_in" ? [] : [{ icon: Type, label: t("collections.font"), value: t("collections.fontValue", { font: c.font }) }]),
  ]
  return (
    <Card className="gap-3 py-5" data-testid="collection-found">
      <CardHeader className="px-5">
        <CardTitle className="text-base">{t("collections.found")}</CardTitle>
        <CardDescription>{t(`collections.layoutHint.${c.layout}`)}</CardDescription>
        <CardAction><DecisionBadge decidedBy={c.analysis.decidedBy} confidence={c.analysis.confidence} /></CardAction>
      </CardHeader>
      <CardContent className="space-y-3 px-5">
        <dl className="space-y-2 text-sm">
          {rows.map((r) => (
            <div key={r.label} className="grid grid-cols-[6.5rem_minmax(0,1fr)] gap-2">
              <dt className="flex items-center gap-1.5 text-muted-foreground"><r.icon className="size-3.5" />{r.label}</dt>
              <dd className="min-w-0">
                <span className={cn(r.warn && "font-medium text-violet-800 dark:text-violet-200")}>{r.value}</span>
                {r.sub ? <span className="block text-xs text-muted-foreground">{r.sub}</span> : null}
              </dd>
            </div>
          ))}
        </dl>
        {c.analysis.note ? <AiNote text={c.analysis.note} /> : null}
        <p className="rounded-md bg-muted/60 px-2.5 py-1.5 text-xs text-muted-foreground">
          <WandSparkles className="mr-1 inline size-3.5 align-[-3px]" />
          {t(`media.plan.${c.plan}`)}
        </p>
      </CardContent>
    </Card>
  )
}

function AiNote({ text }) {
  return (
    <p className="flex gap-1.5 rounded-md bg-violet-50 px-2.5 py-1.5 text-xs leading-relaxed text-violet-900 dark:bg-violet-950 dark:text-violet-100">
      <Bot className="mt-px size-3.5 shrink-0" />
      {text}
    </p>
  )
}

/* ---------------- What is never downloaded ---------------- */

function SkippedCard({ c }) {
  const { t } = useT()
  const [open, setOpen] = useState(c.state === "ready")
  if (!c.skipped.length) return null
  const files = c.skipped.reduce((n, g) => n + g.files, 0)
  const size = c.skipped.reduce((n, g) => n + g.sizeBytes, 0)
  return (
    <Collapsible open={open} onOpenChange={setOpen}>
      <Card className="gap-0 py-0" data-testid="collection-skipped">
        <CollapsibleTrigger asChild>
          <button className="flex w-full items-center gap-3 px-5 py-4 text-left">
            <FolderTree className="size-4 text-muted-foreground" />
            <div className="min-w-0 flex-1">
              <p className="text-base font-semibold">{t("collections.skippedTitle")} <span className="font-normal text-muted-foreground">· {t(files === 1 ? "collections.skippedCountOne" : "collections.skippedCount", { files, size: formatBytes(size) })}</span></p>
              <p className="text-sm text-muted-foreground">{t("collections.skippedDesc")}</p>
            </div>
            <ChevronDown className={cn("size-4 text-muted-foreground transition-transform", open && "rotate-180")} />
          </button>
        </CollapsibleTrigger>
        <CollapsibleContent>
          <div className="divide-y border-t">
            {c.skipped.map((g) => (
              <div key={`${g.folder}-${g.kind}`} className="grid gap-1 px-5 py-2.5 text-sm sm:grid-cols-[12rem_minmax(0,1fr)_7rem]">
                <p className="truncate font-medium">{g.folder || t("collections.rootFolder")}</p>
                <div className="min-w-0">
                  <p className="text-xs text-muted-foreground">{t(`collections.kind.${g.kind}`)}</p>
                  <p className="truncate font-mono text-[11px] text-muted-foreground" title={g.samples.join(" · ")}>{g.samples.join(" · ")}</p>
                </div>
                <p className="text-xs tabular-nums text-muted-foreground sm:text-right">{t(g.files === 1 ? "collections.skippedCountOne" : "collections.skippedCount", { files: g.files, size: formatBytes(g.sizeBytes) })}</p>
              </div>
            ))}
          </div>
        </CollapsibleContent>
      </Card>
    </Collapsible>
  )
}

/* ---------------- Dialogs ---------------- */

function RemoveDialog({ open, onOpenChange, onConfirm }) {
  const { t } = useT()
  const [alsoData, setAlsoData] = useState(true)
  return (
    <AlertDialog open={open} onOpenChange={onOpenChange}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>{t("collections.removeTitle")}</AlertDialogTitle>
          <AlertDialogDescription>{t("collections.removeDesc")}</AlertDialogDescription>
        </AlertDialogHeader>
        <label className="flex items-center gap-2 text-sm">
          <Checkbox checked={alsoData} onCheckedChange={(v) => setAlsoData(!!v)} />
          {t("collections.removeData")}
        </label>
        <AlertDialogFooter>
          <AlertDialogCancel>{t("common.cancel")}</AlertDialogCancel>
          <AlertDialogAction className="bg-destructive text-white hover:bg-destructive/90" onClick={() => onConfirm(alsoData)} data-testid="collection-remove-confirm">
            {t("collections.remove")}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}

function CollectionSkeleton() {
  return (
    <div className="space-y-5 p-6">
      <div className="flex gap-5">
        <Skeleton className="aspect-[2/3] w-28 rounded-lg" />
        <div className="flex-1 space-y-3">
          <Skeleton className="h-8 w-1/2" />
          <Skeleton className="h-4 w-3/4" />
          <Skeleton className="h-5 w-1/3" />
        </div>
      </div>
      <div className="grid gap-5 xl:grid-cols-2">
        <Skeleton className="h-48" />
        <Skeleton className="h-48" />
      </div>
      <Skeleton className="h-96" />
    </div>
  )
}
