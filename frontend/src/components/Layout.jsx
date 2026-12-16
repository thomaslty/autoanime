import { useState } from "react"
import { Link, useLocation } from "react-router"
import {
  CalendarDays, Clapperboard, Database, Download, FlaskConical, FolderSearch, HardDrive, ListChecks, PackagePlus, RotateCcw, Search, Settings, Zap,
} from "lucide-react"
import {
  Sidebar, SidebarContent, SidebarFooter, SidebarGroup, SidebarGroupContent, SidebarHeader, SidebarInset, SidebarMenu,
  SidebarMenuBadge, SidebarMenuButton, SidebarMenuItem, SidebarProvider, SidebarSeparator, SidebarTrigger,
} from "@/components/ui/sidebar"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Progress } from "@/components/ui/progress"
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu"
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip"
import { getSystemStatus, now, retryMigration } from "@/api/client"
import { useApi, useEvents } from "@/hooks/useApi"
import { useT } from "@/i18n"
import { StatusDot, TvdbAttribution } from "@/components/common"
import { formatAgo, formatBytes } from "@/lib/format"
import { cn } from "@/lib/utils"

const NAV = [
  { key: "wall", href: "/", icon: CalendarDays },
  { key: "library", href: "/anime", icon: Clapperboard },
  { key: "search", href: "/search", icon: Search },
  { key: "backfill", href: "/collections", icon: PackagePlus },
  { key: "folders", href: "/folders", icon: FolderSearch },
  { key: "downloads", href: "/downloads", icon: Download },
  { key: "queue", href: "/queue", icon: ListChecks },
  { key: "settings", href: "/settings", icon: Settings },
]

function isActive(pathname, href) {
  if (href === "/") return pathname === "/"
  return pathname === href || pathname.startsWith(`${href}/`)
}

function AppSidebar({ status }) {
  const { t } = useT()
  const { pathname } = useLocation()
  const libraryOk = status?.library?.state === "ok"
  return (
    <Sidebar collapsible="icon" className="overflow-hidden">
      <SidebarHeader className="flex flex-row items-center justify-between py-4">
        <Link to="/" className="flex items-center gap-2 px-2 group-data-[collapsible=icon]:hidden">
          <img src="/favicon.svg" alt="" className="size-6" />
          <span className="text-lg font-bold">AutoAnime</span>
        </Link>
        <SidebarTrigger className="size-7" />
      </SidebarHeader>
      <SidebarSeparator />
      <SidebarContent>
        <SidebarGroup>
          <SidebarGroupContent>
            <SidebarMenu>
              {NAV.map((item) => (
                <SidebarMenuItem key={item.href}>
                  <SidebarMenuButton asChild tooltip={t(`nav.${item.key}`)} isActive={isActive(pathname, item.href)}>
                    <Link to={item.href}>
                      <item.icon className="size-4" />
                      <span>{t(`nav.${item.key}`)}</span>
                    </Link>
                  </SidebarMenuButton>
                  {item.key === "folders" && status?.unmatchedFolders ? (
                    <SidebarMenuBadge className="tabular-nums">{status.unmatchedFolders}</SidebarMenuBadge>
                  ) : null}
                  {item.key === "downloads" && status?.activeDownloads ? (
                    <SidebarMenuBadge className="tabular-nums">{status.activeDownloads}</SidebarMenuBadge>
                  ) : null}
                  {item.key === "queue" && status?.failedJobs ? (
                    <SidebarMenuBadge className="rounded-full bg-red-500 px-1.5 text-white">{status.failedJobs}</SidebarMenuBadge>
                  ) : null}
                </SidebarMenuItem>
              ))}
            </SidebarMenu>
          </SidebarGroupContent>
        </SidebarGroup>
      </SidebarContent>
      <SidebarFooter className="p-4 group-data-[collapsible=icon]:hidden">
        <TooltipProvider>
          <div className="space-y-2 text-xs text-muted-foreground">
            <FooterRow icon={Database} ok label={t("health.database")} tip={t("health.ok")} />
            <FooterRow icon={Zap} ok={status?.engine?.state === "ok"} label={t("health.engine")} tip={status?.engine?.version} />
            <FooterRow
              icon={HardDrive}
              ok={libraryOk}
              warn={!libraryOk}
              label={t("health.library", { path: status?.library?.path || "/media" })}
              tip={libraryOk ? t("health.free", { size: formatBytes(status?.library?.freeBytes) }) : t("health.unreachable")}
            />
            <TvdbAttribution short className="block pt-1 text-[11px]" />
          </div>
        </TooltipProvider>
      </SidebarFooter>
    </Sidebar>
  )
}

function FooterRow({ icon: Icon, ok, warn, label, tip }) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <div className="flex items-center gap-2">
          <StatusDot ok={ok} warn={warn} />
          <Icon className="size-3.5" />
          <span className="truncate">{label}</span>
        </div>
      </TooltipTrigger>
      {tip ? <TooltipContent side="right">{tip}</TooltipContent> : null}
    </Tooltip>
  )
}

/** First-start import: which step runs now, or why it paused and when it retries. */
function MigrationBanner({ migration, onChange }) {
  const { t } = useT()
  const [retrying, setRetrying] = useState(false)
  const steps = migration.steps
  const index = steps.findIndex((s) => s.state !== "done")
  const step = steps[index]
  if (!step) return null
  const source = t(`migration.source.${step.id}`)
  if (step.state === "failed") {
    return (
      <Alert className="rounded-none border-x-0 border-t-0 border-amber-300 bg-amber-50 text-amber-900 dark:bg-amber-950 dark:text-amber-100" data-testid="migration-banner">
        <Database className="size-4" />
        <AlertTitle>{t("banner.migrationFailedTitle", { source })}</AlertTitle>
        <AlertDescription className="flex flex-wrap items-center gap-x-3 gap-y-2 text-amber-800 dark:text-amber-200">
          <span>
            {t(`errors.${step.error.code}`, step.error.detail)} · {t("queue.nextRetry", { ago: formatAgo(step.nextRetryAt, now(), t) })}
          </span>
          <Button
            size="xs"
            variant="outline"
            disabled={retrying}
            onClick={async () => {
              setRetrying(true)
              try {
                onChange(await retryMigration())
              } finally {
                setRetrying(false)
              }
            }}
          >
            <RotateCcw className={cn(retrying && "animate-spin")} />
            {t("banner.migrationRetryNow")}
          </Button>
        </AlertDescription>
      </Alert>
    )
  }
  return (
    <Alert className="rounded-none border-x-0 border-t-0 border-blue-200 bg-blue-50 text-blue-950 dark:bg-blue-950 dark:text-blue-50" data-testid="migration-banner">
      <Database className="size-4" />
      <AlertTitle>{t("banner.migrationTitle")}</AlertTitle>
      <AlertDescription className="text-blue-900 dark:text-blue-100">
        <span>{t("banner.migrationStep", { n: index + 1, count: steps.length, source, done: step.done, total: step.total })}</span>
        <Progress value={(step.done / step.total) * 100} className="mt-2 h-1.5 w-full max-w-md bg-blue-200 [&>div]:bg-blue-600" />
      </AlertDescription>
    </Alert>
  )
}

export function Layout({ children }) {
  const { t } = useT()
  const { data: status, setData } = useApi(getSystemStatus, [])
  useEvents((e) => {
    if (e.type === "migration.updated") setData((s) => (s ? { ...s, migration: e.payload } : s))
    if (e.type === "folders.updated") setData((s) => (s ? { ...s, unmatchedFolders: e.payload.count } : s))
    if (e.type === "torrent.updated" || e.type === "torrent.removed" || e.type === "job.updated") {
      getSystemStatus().then((s) => setData((prev) => (prev ? { ...prev, activeDownloads: s.activeDownloads, failedJobs: s.failedJobs } : s)))
    }
  })
  const libraryDown = status?.library?.state === "unreachable"
  const migration = status?.migration
  return (
    <SidebarProvider>
      <AppSidebar status={status} />
      <SidebarInset className="min-w-0">
        {libraryDown ? (
          <Alert className="rounded-none border-x-0 border-t-0 border-amber-300 bg-amber-50 text-amber-900 dark:bg-amber-950 dark:text-amber-100">
            <HardDrive className="size-4" />
            <AlertTitle>{t("banner.libraryDownTitle", { path: status.library.path })}</AlertTitle>
            <AlertDescription className="text-amber-800 dark:text-amber-200">{t("banner.libraryDownBody")}</AlertDescription>
          </Alert>
        ) : null}
        {migration?.state === "running" ? <MigrationBanner migration={migration} onChange={(m) => setData((s) => ({ ...s, migration: m }))} /> : null}
        <main className="flex-1">{children}</main>
      </SidebarInset>
    </SidebarProvider>
  )
}
