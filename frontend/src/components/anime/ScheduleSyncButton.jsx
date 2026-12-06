import { useState } from "react"
import { ChevronDown, RefreshCw } from "lucide-react"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { useToast } from "@/components/common"
import { useT } from "@/i18n"
import { cn } from "@/lib/utils"

const SCHEDULE_SITES = ["bgm_tv", "bangumi_data", "acgsecrets", "syoboi"]

/**
 * The Schedule's split Sync button. The main part goes down the site list and stops at the first that answers
 * (sync(null)); the arrow lists the four sites, to sync only one (sync("acgsecrets")). Toasts the result.
 */
export function ScheduleSyncButton({ sync, onSynced }) {
  const { t } = useT()
  const toast = useToast()
  const [busy, setBusy] = useState(false)

  const run = async (site) => {
    setBusy(true)
    try {
      const r = await sync(site)
      const failed = r.tried.filter((x) => !x.ok).map((x) => t(`schedule.site.${x.site}`))
      toast({
        variant: "success",
        title: t("schedule.synced", { site: t(`schedule.site.${r.site}`), shows: r.shows }),
        description: failed.length ? t("schedule.notAnswered", { sites: failed.join(", ") }) : undefined,
      })
      onSynced?.(r)
    } catch (e) {
      toast({ variant: "error", title: t(`errors.${e.code || "unknown"}`, e.detail || {}) })
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="inline-flex" data-testid="schedule-sync">
      <Button variant="outline" size="sm" className="rounded-r-none" disabled={busy} onClick={() => run(null)} data-testid="schedule-sync-list">
        <RefreshCw className={cn(busy && "animate-spin")} />
        {t("schedule.sync")}
      </Button>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="outline" size="icon-sm" className="-ml-px rounded-l-none" disabled={busy} aria-label={t("schedule.syncFrom")} data-testid="schedule-sync-menu">
            <ChevronDown />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-48">
          <DropdownMenuLabel className="text-xs text-muted-foreground">{t("schedule.syncFrom")}</DropdownMenuLabel>
          {SCHEDULE_SITES.map((site, i) => (
            <DropdownMenuItem key={site} onSelect={() => run(site)} data-testid={`schedule-sync-${site}`}>
              <span className="w-3 text-xs tabular-nums text-muted-foreground">{i + 1}</span>
              {t(`schedule.site.${site}`)}
            </DropdownMenuItem>
          ))}
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  )
}
