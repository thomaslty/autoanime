import { Link } from "react-router"
import { PackagePlus } from "lucide-react"
import { Card } from "@/components/ui/card"
import { listCollections, now } from "@/api/client"
import { useApi, useEvents } from "@/hooks/useApi"
import { useT } from "@/i18n"
import { EmptyState, ErrorState, GridSkeleton, PageHeader } from "@/components/common"
import { CollectionStateBadge } from "@/components/anime/BackfillDialog"
import { formatAgo } from "@/lib/format"

/** The sidebar's Backfill: every backfill already made, newest first, each opening its page. Starting one stays on the show's season tab. */
export function BackfillPage() {
  const { t, title } = useT()
  const list = useApi(() => listCollections(), [])
  useEvents((e) => {
    if (e.type === "collection.updated") {
      if (!list.data?.some((c) => c.id === e.payload.id)) return list.reload({ quiet: true })
      list.setData((rows) => rows?.map((c) => (c.id === e.payload.id ? e.payload : c)))
    }
    if (e.type === "collection.removed") list.setData((rows) => rows?.filter((c) => c.id !== e.payload.id))
  })

  return (
    <div>
      <PageHeader title={t("nav.backfill")} description={t("backfill.listDesc")} />
      <div className="px-6 py-5">
        {list.loading && !list.data ? (
          <GridSkeleton count={4} className="space-y-2" item="h-16" />
        ) : list.error ? (
          <ErrorState error={list.error} onRetry={() => list.reload()} />
        ) : list.data.length === 0 ? (
          <EmptyState icon={PackagePlus} title={t("backfill.listEmpty")} description={t("backfill.listEmptyHint")} />
        ) : (
          <Card className="gap-0 divide-y overflow-hidden py-0">
            {list.data.map((c) => (
              <Link
                key={c.id}
                to={`/collections/${c.id}`}
                className="grid items-center gap-x-4 gap-y-1.5 px-5 py-3 hover:bg-accent/50 sm:grid-cols-[10rem_minmax(0,1fr)_auto]"
                data-testid={`backfill-row-${c.id}`}
              >
                <div className="flex flex-col items-start gap-1">
                  <CollectionStateBadge state={c.state} />
                  {/* the files, and so the episodes it brings, are known once its file list is read */}
                  <span className="text-xs tabular-nums text-muted-foreground">
                    {t("collections.inLibrary", { n: c.counts.inLibrary, total: c.counts.episodes || c.anime.episodeCount })}
                  </span>
                </div>
                <div className="min-w-0">
                  <p className="truncate text-sm font-semibold">{title(c.anime)} · {t("common.seasonN", { n: c.anime.season })}</p>
                  <p className="truncate font-mono text-[11px] text-muted-foreground" title={c.title}>{c.title}</p>
                </div>
                <span className="text-xs text-muted-foreground">{formatAgo(c.addedAt, now(), t)}</span>
              </Link>
            ))}
          </Card>
        )}
      </div>
    </div>
  )
}
