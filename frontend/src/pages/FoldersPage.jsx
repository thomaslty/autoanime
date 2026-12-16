import { useState } from "react"
import { FolderCheck } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { listFolders } from "@/api/client"
import { useApi, useEvents } from "@/hooks/useApi"
import { useT } from "@/i18n"
import { EmptyState, ErrorState, GridSkeleton, PageHeader } from "@/components/common"
import { MatchFolderDialog } from "@/components/anime/MatchFolderDialog"
import { folderLine } from "@/lib/format"

/** The sidebar's Unmatched folders: every folder in /media no show in My anime has, each with a Match button. */
export function FoldersPage() {
  const { t } = useT()
  const list = useApi(listFolders, [])
  const [matching, setMatching] = useState(null)
  useEvents((e) => {
    if (e.type === "folders.updated") list.reload({ quiet: true })
  })

  return (
    <div>
      <PageHeader title={t("nav.folders")} description={t("unmatched.desc")} />
      <div className="px-6 py-5">
        {!list.data && !list.error ? (
          <GridSkeleton count={4} className="space-y-2" item="h-16" />
        ) : list.error ? (
          <ErrorState error={list.error} onRetry={() => list.reload()} />
        ) : list.data.length === 0 ? (
          <EmptyState icon={FolderCheck} title={t("unmatched.empty")} description={t("unmatched.emptyHint")} />
        ) : (
          <Card className="gap-0 divide-y overflow-hidden py-0">
            {list.data.map((f) => (
              <div key={f.folder} className="flex items-center gap-4 px-5 py-3" data-testid="folder-row">
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-semibold" title={f.folder}>{f.folder}</p>
                  <p className="text-xs text-muted-foreground">{folderLine(f, t)}</p>
                </div>
                <Button variant="outline" size="sm" onClick={() => setMatching(f)}>{t("unmatched.match")}</Button>
              </div>
            ))}
          </Card>
        )}
      </div>

      <MatchFolderDialog
        folder={matching}
        open={!!matching}
        onOpenChange={(o) => !o && setMatching(null)}
        onMatched={() => list.reload({ quiet: true })}
      />
    </div>
  )
}
