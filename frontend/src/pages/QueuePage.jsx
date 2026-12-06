import { useState } from "react"
import { Link } from "react-router"
import { Download, FileSearch, FolderInput, Layers, Loader2, Rss, ScanSearch, X, RotateCcw, Film, WandSparkles } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Badge } from "@/components/ui/badge"
import { Card, CardContent } from "@/components/ui/card"
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { cancelJob, getQueues, listJobs, now, retryJob } from "@/api/client"
import { useApi, useEvents } from "@/hooks/useApi"
import { useT } from "@/i18n"
import { EmptyState, ErrorState, PageHeader, useToast } from "@/components/common"
import { formatAgo, formatDateTime } from "@/lib/format"
import { cn } from "@/lib/utils"

const QUEUE_ICON = { fetch: Rss, match: ScanSearch, download: Download, import: FolderInput, media: Film, convert: WandSparkles, collection: Layers }
const STATUS_CLS = {
  todo: "bg-secondary text-secondary-foreground",
  doing: "bg-blue-100 text-blue-800 dark:bg-blue-950 dark:text-blue-200",
  succeeded: "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200",
  failed: "bg-red-100 text-red-700 dark:bg-red-950 dark:text-red-200",
  cancelled: "bg-muted text-muted-foreground",
}

export function QueuePage() {
  const { t, language, title } = useT()
  const toast = useToast()
  const [queue, setQueue] = useState("all")
  const [status, setStatus] = useState("all")
  const [busy, setBusy] = useState(null)
  const queues = useApi(getQueues, [])
  const jobs = useApi(() => listJobs({ queue, status }), [queue, status])
  useEvents((e) => {
    if (e.type === "job.updated") {
      jobs.reload({ quiet: true })
      queues.reload({ quiet: true })
    }
  })
  const appNow = now()

  const act = async (id, fn, msg) => {
    setBusy(id)
    try {
      await fn()
      if (msg) toast({ title: msg })
      jobs.reload({ quiet: true })
      queues.reload({ quiet: true })
    } finally {
      setBusy(null)
    }
  }

  return (
    <div>
      <PageHeader title={t("nav.queue")} description={t("queue.subtitle")} />
      <div className="space-y-5 px-6 py-5">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {(queues.data || []).map((q) => {
            const Icon = QUEUE_ICON[q.id] || FileSearch
            return (
              <button
                key={q.id}
                onClick={() => !q.phase2 && setQueue(queue === q.id ? "all" : q.id)}
                className={cn("text-left", q.phase2 && "cursor-not-allowed")}
                disabled={q.phase2}
              >
                <Card className={cn("h-full gap-2 py-4 transition-colors", queue === q.id && "border-primary ring-1 ring-primary", q.phase2 && "border-dashed opacity-60")}>
                  <CardContent className="px-4">
                    <div className="flex items-center justify-between">
                      <p className="flex items-center gap-1.5 text-sm font-semibold"><Icon className="size-4" />{t(`queue.name.${q.id}`)}</p>
                      {q.phase2 ? <Badge variant="outline" className="text-[10px]">{t("queue.phase2")}</Badge> : <span className="text-[11px] text-muted-foreground">{t("queue.workers", { n: q.workers })}</span>}
                    </div>
                    <p className="mt-1 text-xs text-muted-foreground">{t(`queue.desc.${q.id}`)}</p>
                    {!q.phase2 ? (
                      <div className="mt-3 flex gap-3 text-xs tabular-nums">
                        <span><b className="text-foreground">{q.doing}</b> <span className="text-muted-foreground">{t("queue.doing")}</span></span>
                        <span><b className="text-foreground">{q.todo}</b> <span className="text-muted-foreground">{t("queue.todo")}</span></span>
                        <span className={cn(q.failed && "text-red-600")}><b>{q.failed}</b> {t("queue.failed")}</span>
                      </div>
                    ) : null}
                    {!q.phase2 ? <p className="mt-1 text-[11px] text-muted-foreground">{t("queue.done24h", { n: q.succeeded24h })}</p> : null}
                  </CardContent>
                </Card>
              </button>
            )
          })}
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <Tabs value={status} onValueChange={setStatus}>
            <TabsList>
              {["all", "doing", "todo", "failed", "succeeded"].map((s) => (
                <TabsTrigger key={s} value={s}>{t(`queue.status.${s}`)}</TabsTrigger>
              ))}
            </TabsList>
          </Tabs>
          {queue !== "all" ? (
            <Button variant="ghost" size="sm" onClick={() => setQueue("all")}>
              <X />
              {t(`queue.name.${queue}`)}
            </Button>
          ) : null}
        </div>

        <Card className="py-0">
          <CardContent className="px-0">
            {jobs.loading && !jobs.data ? (
              <div className="flex justify-center py-16"><Loader2 className="size-5 animate-spin text-muted-foreground" /></div>
            ) : jobs.error ? (
              <ErrorState error={jobs.error} onRetry={() => jobs.reload()} compact />
            ) : jobs.data.length === 0 ? (
              <EmptyState icon={ScanSearch} title={t("queue.empty")} />
            ) : (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead className="w-28 pl-5">{t("queue.col.time")}</TableHead>
                    <TableHead className="w-24">{t("queue.col.queue")}</TableHead>
                    <TableHead>{t("queue.col.job")}</TableHead>
                    <TableHead className="w-24">{t("queue.col.status")}</TableHead>
                    <TableHead className="w-16 text-right">{t("queue.col.attempts")}</TableHead>
                    <TableHead className="w-28 pr-5 text-right">{t("queue.col.actions")}</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {jobs.data.map((j) => (
                    <TableRow key={j.id} data-testid={`job-${j.id}`}>
                      <TableCell className="pl-5 text-xs tabular-nums text-muted-foreground">
                        {j.status === "todo" ? t("queue.scheduled", { ago: formatAgo(j.createdAt, appNow, t) }) : formatDateTime(j.startedAt, language)}
                      </TableCell>
                      <TableCell className="text-xs">{t(`queue.name.${j.queue}`)}</TableCell>
                      <TableCell className="max-w-0">
                        <p className="truncate text-sm">
                          {t(`queue.task.${j.task}`, j.target)}{" "}
                          {j.target.animeId ? (
                            <Link to={`/anime/${j.target.animeId}`} className="text-muted-foreground hover:text-foreground hover:underline">
                              {title(j.target)}
                            </Link>
                          ) : j.target.collectionId ? (
                            <Link to={`/collections/${j.target.collectionId}`} className="text-muted-foreground hover:text-foreground hover:underline">
                              {t("collections.one")}
                            </Link>
                          ) : null}
                        </p>
                        {j.error ? (
                          <p className="truncate text-xs text-red-600">
                            {t(`errors.${j.error.code}`, j.error.detail || {})}
                            {j.nextRetryAt ? ` · ${t("queue.nextRetry", { ago: formatAgo(j.nextRetryAt, appNow, t) })}` : ""}
                          </p>
                        ) : null}
                      </TableCell>
                      <TableCell>
                        <span className={cn("inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium", STATUS_CLS[j.status])}>
                          {j.status === "doing" ? <Loader2 className="size-3 animate-spin" /> : null}
                          {t(`queue.status.${j.status}`)}
                        </span>
                      </TableCell>
                      <TableCell className="text-right text-xs tabular-nums text-muted-foreground">{j.maxAttempts ? `${j.attempts}/${j.maxAttempts}` : j.attempts}</TableCell>
                      <TableCell className="pr-5 text-right">
                        {j.status === "failed" ? (
                          <Button size="xs" variant="outline" disabled={busy === j.id} onClick={() => act(j.id, () => retryJob(j.id), t("queue.retried"))} data-testid="retry-job">
                            <RotateCcw className={cn(busy === j.id && "animate-spin")} />
                            {t("common.retry")}
                          </Button>
                        ) : j.status === "todo" ? (
                          <Button size="xs" variant="ghost" disabled={busy === j.id} onClick={() => act(j.id, () => cancelJob(j.id))}>
                            {t("common.cancel")}
                          </Button>
                        ) : null}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
          </CardContent>
        </Card>
        <p className="text-xs text-muted-foreground">{t("queue.footnote")}</p>
      </div>
    </div>
  )
}
