import { useMemo, useState } from "react"
import { Link } from "react-router"
import { AlertCircle, ArrowDown, ArrowUp, Download, HardDrive, Layers, Loader2, Pause, Play, RotateCcw, Trash2 } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Checkbox } from "@/components/ui/checkbox"
import { Progress } from "@/components/ui/progress"
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from "@/components/ui/alert-dialog"
import { getSystemStatus, listDownloads, now, pauseDownload, removeDownload, resumeDownload, retryDownload, torrentToRow } from "@/api/client"
import { useApi, useEvents } from "@/hooks/useApi"
import { useT } from "@/i18n"
import { EmptyState, ErrorState, PageHeader, useToast } from "@/components/common"
import { formatAgo, formatBytes, formatEta, formatRate, pad2 } from "@/lib/format"
import { cn } from "@/lib/utils"

const GROUPS = {
  active: ["metadata", "queued", "downloading", "paused", "error"],
  seeding: ["seeding"],
  finished: ["finished"],
  error: ["error"],
}

const STATE_CLS = {
  metadata: "text-muted-foreground",
  queued: "text-muted-foreground",
  downloading: "text-blue-700 dark:text-blue-300",
  paused: "text-muted-foreground",
  seeding: "text-emerald-700 dark:text-emerald-400",
  finished: "text-muted-foreground",
  error: "text-red-600",
}

export function DownloadsPage() {
  const { t } = useT()
  const toast = useToast()
  const [tab, setTab] = useState("active")
  const [removing, setRemoving] = useState(null)
  const [busy, setBusy] = useState(null)
  const list = useApi(listDownloads, [])
  const status = useApi(getSystemStatus, [])
  const media = status.data?.library?.state // undefined while the status loads: the card shows "—", never Unreachable
  useEvents((e) => {
    if (e.type === "torrent.updated") {
      if (!list.data?.some((r) => r.id === e.payload.id)) return list.reload({ quiet: true })
      list.setData((rows) => rows?.map((r) => (r.id === e.payload.id ? torrentToRow({ ...r, ...e.payload }) : r)))
    }
    if (e.type === "torrent.removed") list.setData((rows) => rows?.filter((r) => r.id !== e.payload.id))
  })
  const rows = useMemo(() => list.data || [], [list.data])
  const shown = useMemo(() => rows.filter((r) => GROUPS[tab].includes(r.state)), [rows, tab])
  const down = rows.reduce((n, r) => n + (r.state === "downloading" ? r.downRate : 0), 0)
  const up = rows.reduce((n, r) => n + (r.state === "seeding" || r.state === "downloading" ? r.upRate : 0), 0)
  const count = (g) => rows.filter((r) => GROUPS[g].includes(r.state)).length

  const act = async (key, fn) => {
    setBusy(key)
    try {
      const r = await fn()
      if (r && r.id && r.infoHash) list.setData((rows) => rows.map((x) => (x.id === r.id ? r : x)))
    } catch (e) {
      toast({ variant: "error", title: t(`errors.${e.code || "unknown"}`, e.detail || {}) })
    } finally {
      setBusy(null)
    }
  }

  return (
    <div>
      <PageHeader title={t("nav.downloads")} description={t("downloads.subtitle")} />
      <div className="space-y-5 px-6 py-5">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <Stat icon={ArrowDown} label={t("downloads.statDown")} value={formatRate(down)} sub={t("downloads.statActive", { n: count("active") })} />
          <Stat icon={ArrowUp} label={t("downloads.statUp")} value={formatRate(up)} sub={t("downloads.statSeeding", { n: count("seeding") })} />
          <Stat icon={HardDrive} label="/downloads" value={formatBytes(status.data?.downloads?.freeBytes)} sub={t("downloads.free")} />
          <Stat icon={HardDrive} label="/media" value={media === "ok" ? formatBytes(status.data.library.freeBytes) : media === "unreachable" ? t("health.unreachable") : "—"} sub={t("downloads.free")} warn={media === "unreachable"} />
        </div>

        <Tabs value={tab} onValueChange={setTab}>
          <TabsList>
            {Object.keys(GROUPS).map((g) => (
              <TabsTrigger key={g} value={g} className={cn(g === "error" && count("error") && "text-red-600")}>
                {t(`downloads.tab.${g}`)}
                <span className="tabular-nums text-muted-foreground">{count(g)}</span>
              </TabsTrigger>
            ))}
          </TabsList>
        </Tabs>

        <Card className="py-0">
          <CardContent className="px-0">
            {list.loading && !list.data ? (
              <div className="flex justify-center py-16"><Loader2 className="size-5 animate-spin text-muted-foreground" /></div>
            ) : list.error ? (
              <ErrorState error={list.error} onRetry={() => list.reload()} compact />
            ) : shown.length === 0 ? (
              <EmptyState icon={Download} title={t(`downloads.empty.${tab}`)} />
            ) : (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead className="pl-5">{t("downloads.col.name")}</TableHead>
                    <TableHead className="w-56">{t("downloads.col.progress")}</TableHead>
                    <TableHead className="w-24 text-right">{t("downloads.col.size")}</TableHead>
                    <TableHead className="w-28 text-right">{t("downloads.col.speed")}</TableHead>
                    <TableHead className="w-24 text-right">{t("downloads.col.ratio")}</TableHead>
                    <TableHead className="w-28 pr-5 text-right">{t("downloads.col.actions")}</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {shown.map((r) => (
                    <TableRow key={r.id} data-testid={`torrent-${r.id}`}>
                      <TableCell className="max-w-0 pl-5">
                        {r.collectionId ? (
                          <Link to={`/collections/${r.collectionId}`} className="flex items-center gap-1.5 truncate font-medium hover:underline">
                            <Layers className="size-3.5 shrink-0 text-muted-foreground" />
                            <span className="truncate">{r.animeNameZh} · {t("collections.one")} · {t("collections.filesOf", { picked: r.filesPicked, total: r.filesTotal })}</span>
                          </Link>
                        ) : (
                          <Link to={`/anime/${r.animeId}?season=${r.seasonNumber}`} className="block truncate font-medium hover:underline">
                            {r.animeNameZh} · {t("common.episodeN", { n: r.episodeNumber })}
                          </Link>
                        )}
                        <p className="truncate font-mono text-[11px] text-muted-foreground" title={r.name}>{r.name}</p>
                        {r.state === "error" ? (
                          <p className="mt-1 flex items-center gap-1 text-xs font-medium text-red-600">
                            <AlertCircle className="size-3.5" />
                            {t(`errors.${r.error.code}`, r.error.detail || {})}
                          </p>
                        ) : null}
                      </TableCell>
                      <TableCell>
                        <div className="flex items-center justify-between text-xs">
                          <span className={cn("font-medium", STATE_CLS[r.state])}>{t(`downloads.state.${r.state}`)}</span>
                          <span className="tabular-nums text-muted-foreground">
                            {r.state === "downloading" ? `${Math.floor(r.progress * 100)}% · ${formatEta(r.etaSeconds, t)}` : r.state === "seeding" ? t("downloads.seedUntil", { ago: formatAgo(r.seedingEndsAt, now(), t) }) : `${Math.floor(r.progress * 100)}%`}
                          </span>
                        </div>
                        <Progress
                          value={r.progress * 100}
                          className={cn("mt-1 h-1.5", r.state === "error" && "[&>div]:bg-red-500", r.state === "seeding" && "[&>div]:bg-emerald-500", r.state === "finished" && "[&>div]:bg-muted-foreground/40")}
                        />
                        {r.state === "finished" ? <p className="mt-1 text-[11px] text-muted-foreground">{t("downloads.copyDeleted")}</p> : null}
                      </TableCell>
                      <TableCell className="text-right text-xs tabular-nums">{formatBytes(r.sizeBytes)}</TableCell>
                      <TableCell className="text-right text-xs tabular-nums">
                        {r.state === "downloading" ? <div>↓ {formatRate(r.downRate)}</div> : null}
                        {r.state === "seeding" || r.state === "downloading" ? <div className="text-muted-foreground">↑ {formatRate(r.upRate)}</div> : "—"}
                      </TableCell>
                      <TableCell className="text-right text-xs tabular-nums">{r.ratio.toFixed(2)}</TableCell>
                      <TableCell className="pr-5 text-right">
                        <div className="flex justify-end gap-1">
                          {r.state === "error" ? (
                            <Button size="xs" onClick={() => act(r.id, () => retryDownload(r.id))} disabled={busy === r.id} data-testid="retry-download">
                              <RotateCcw className={cn(busy === r.id && "animate-spin")} />
                              {t("common.retry")}
                            </Button>
                          ) : r.state === "paused" ? (
                            <Button variant="ghost" size="icon-xs" onClick={() => act(r.id, () => resumeDownload(r.id))} aria-label={t("downloads.resume")}><Play /></Button>
                          ) : r.state === "downloading" || r.state === "seeding" ? (
                            <Button variant="ghost" size="icon-xs" onClick={() => act(r.id, () => pauseDownload(r.id))} aria-label={t("downloads.pause")}><Pause /></Button>
                          ) : null}
                          {r.state !== "finished" && !r.collectionId ? (
                            <Button variant="ghost" size="icon-xs" onClick={() => setRemoving(r)} aria-label={t("common.remove")}><Trash2 /></Button>
                          ) : null}
                        </div>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
          </CardContent>
        </Card>
        <p className="text-xs text-muted-foreground">{t("downloads.footnote")}</p>
      </div>
      <RemoveDialog row={removing} onOpenChange={(o) => !o && setRemoving(null)} onConfirm={async () => { await removeDownload(removing.id); setRemoving(null) }} />
    </div>
  )
}

function Stat({ icon: Icon, label, value, sub, warn }) {
  return (
    <Card className="gap-1 py-4">
      <CardContent className="px-4">
        <p className="flex items-center gap-1.5 text-xs text-muted-foreground"><Icon className="size-3.5" />{label}</p>
        <p className={cn("mt-1 text-xl font-semibold tabular-nums", warn && "text-amber-600")}>{value}</p>
        <p className="text-xs text-muted-foreground">{sub}</p>
      </CardContent>
    </Card>
  )
}

function RemoveDialog({ row, onOpenChange, onConfirm }) {
  const { t } = useT()
  const [alsoData, setAlsoData] = useState(true)
  return (
    <AlertDialog open={!!row} onOpenChange={onOpenChange}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>{t("downloads.removeTitle", { name: row ? `${row.animeNameZh} ${t("common.episodeN", { n: row.episodeNumber })}` : "" })}</AlertDialogTitle>
          <AlertDialogDescription>{row?.state === "downloading" ? t("downloads.removeDescActive") : t("downloads.removeDescSeeding")}</AlertDialogDescription>
        </AlertDialogHeader>
        <label className="flex items-center gap-2 text-sm">
          <Checkbox checked={alsoData} onCheckedChange={(v) => setAlsoData(!!v)} />
          {t("downloads.removeData")}
        </label>
        <AlertDialogFooter>
          <AlertDialogCancel>{t("common.cancel")}</AlertDialogCancel>
          <AlertDialogAction className="bg-destructive text-white hover:bg-destructive/90" onClick={onConfirm}>{t("common.remove")}</AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}

export { pad2 }
