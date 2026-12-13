import { useMemo, useState } from "react"
import { useNavigate } from "react-router"
import { CalendarDays, Check, Clock, HandHeart, Loader2, Plus, Search, X } from "lucide-react"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { addAnime, declineRequest, listRequests, now } from "@/api/client"
import { useAuth } from "@/auth"
import { useApi, useEvents } from "@/hooks/useApi"
import { useT } from "@/i18n"
import { EmptyState, ErrorState, PageHeader, PosterArt, useToast } from "@/components/common"
import { AddShowDialog } from "@/components/anime/AddShowDialog"
import { formatAgo } from "@/lib/format"
import { cn } from "@/lib/utils"

const TABS = { waiting: ["waiting"], handled: ["added", "declined"] }

const STATE = {
  waiting: { icon: Clock, className: "border-sky-300 text-sky-700 dark:text-sky-300" },
  added: { icon: Check, className: "border-emerald-300 text-emerald-700 dark:text-emerald-400" },
  declined: { icon: X, className: "text-muted-foreground" },
}

/** An admin's inbox of everyone's requests, or a user's own requests: the same list, the admin also gets Add and Decline. */
export function RequestsPage() {
  const { t, title } = useT()
  const { isAdmin } = useAuth()
  const toast = useToast()
  const navigate = useNavigate()
  const [tab, setTab] = useState("waiting")
  const [adding, setAdding] = useState(null)
  const [busy, setBusy] = useState(null)
  const list = useApi(listRequests, [])
  // Added or declined in another tab or by the admin: the list follows
  useEvents((e) => e.type === "request.updated" && list.reload({ quiet: true }))
  const rows = useMemo(() => list.data || [], [list.data])
  const shown = rows.filter((r) => TABS[tab].includes(r.state))
  const count = (k) => rows.filter((r) => TABS[k].includes(r.state)).length

  // A show from the Schedule goes through Add show (which TMDB show is it?); one from Search is a TMDB show already.
  const add = async (r) => {
    if (r.source === "schedule") return setAdding(r)
    setBusy(r.id)
    try {
      const a = await addAnime({ tmdbId: r.tmdbId })
      navigate(`/anime/${a.animeId}?season=${a.seasonNumber}`)
    } catch (e) {
      toast({ variant: "error", title: t(`errors.${e.code || "unknown"}`, e.detail || {}) })
      setBusy(null)
    }
  }

  const decline = async (r) => {
    setBusy(r.id)
    try {
      const next = await declineRequest(r.id)
      list.setData((all) => all.map((x) => (x.id === r.id ? next : x)))
      toast({ variant: "success", title: t("requests.declined", { name: title(r) }) })
    } catch (e) {
      toast({ variant: "error", title: t(`errors.${e.code || "unknown"}`, e.detail || {}) })
    } finally {
      setBusy(null)
    }
  }

  return (
    <div>
      <PageHeader title={isAdmin ? t("nav.requests") : t("nav.myRequests")} description={isAdmin ? t("requests.subtitle") : t("requests.subtitleUser")} />
      <div className="max-w-5xl space-y-5 px-6 py-5">
        <Tabs value={tab} onValueChange={setTab}>
          <TabsList>
            {Object.keys(TABS).map((k) => (
              <TabsTrigger key={k} value={k}>
                {t(`requests.tab.${k}`)}
                <span className="tabular-nums text-muted-foreground">{count(k)}</span>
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
              <EmptyState
                icon={HandHeart}
                title={!isAdmin && rows.length === 0 ? t("requests.emptyUser") : t(`requests.empty.${tab}`)}
              />
            ) : (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead className="pl-5">{t("requests.col.show")}</TableHead>
                    <TableHead className="w-32">{t("requests.col.from")}</TableHead>
                    {isAdmin ? <TableHead className="w-36">{t("requests.col.by")}</TableHead> : null}
                    <TableHead className="w-28">{t("requests.col.when")}</TableHead>
                    <TableHead className={cn("w-28", !(isAdmin && tab === "waiting") && "pr-5")}>{t("requests.col.state")}</TableHead>
                    {isAdmin && tab === "waiting" ? <TableHead className="w-44 pr-5 text-right" /> : null}
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {shown.map((r) => {
                    const state = STATE[r.state]
                    return (
                      <TableRow key={r.id} data-testid={`request-row-${r.id}`}>
                        <TableCell className="max-w-0 pl-5">
                          <div className="flex items-center gap-3">
                            <PosterArt hue={r.hue} src={r.posterUrl} title={title(r)} className="w-10 shrink-0 rounded" />
                            <div className="min-w-0">
                              <p className="truncate font-medium">{title(r)}</p>
                              <p className="truncate text-xs text-muted-foreground">
                                {r.nameJa || r.nameOriginal}
                                {r.firstAirYear ? ` · ${r.firstAirYear}` : ""}
                              </p>
                            </div>
                          </div>
                        </TableCell>
                        <TableCell className="text-xs text-muted-foreground">
                          <span className="inline-flex items-center gap-1.5">
                            {r.source === "schedule" ? <CalendarDays className="size-3.5" /> : <Search className="size-3.5" />}
                            {t(`requests.from.${r.source}`)}
                          </span>
                        </TableCell>
                        {isAdmin ? <TableCell className="truncate text-sm">{r.requestedBy.name}</TableCell> : null}
                        <TableCell className="text-xs text-muted-foreground" title={r.createdAt}>{formatAgo(r.createdAt, now(), t)}</TableCell>
                        <TableCell className={cn(!(isAdmin && tab === "waiting") && "pr-5")}>
                          <Badge variant="outline" className={cn("gap-1", state.className)}>
                            <state.icon className="size-3" />
                            {t(`requests.state.${r.state}`)}
                          </Badge>
                          {r.state !== "waiting" ? <p className="mt-1 text-[11px] text-muted-foreground">{formatAgo(r.updatedAt, now(), t)}</p> : null}
                        </TableCell>
                        {isAdmin && tab === "waiting" ? (
                          <TableCell className="pr-5 text-right">
                            <div className="flex justify-end gap-1.5">
                              <Button size="sm" onClick={() => add(r)} disabled={busy === r.id} data-testid={`add-request-${r.id}`}>
                                {busy === r.id ? <Loader2 className="animate-spin" /> : <Plus />}
                                {t("requests.add")}
                              </Button>
                              <Button size="sm" variant="ghost" onClick={() => decline(r)} disabled={busy === r.id} data-testid={`decline-request-${r.id}`}>
                                {t("requests.decline")}
                              </Button>
                            </div>
                          </TableCell>
                        ) : null}
                      </TableRow>
                    )
                  })}
                </TableBody>
              </Table>
            )}
          </CardContent>
        </Card>
      </div>
      <AddShowDialog entry={adding} open={!!adding} onOpenChange={(o) => !o && setAdding(null)} />
    </div>
  )
}
