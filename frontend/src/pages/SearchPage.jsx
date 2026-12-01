import { useState } from "react"
import { useNavigate, useSearchParams } from "react-router"
import { ArrowRight, Loader2, PackagePlus, Plus, Search } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Badge } from "@/components/ui/badge"
import { Input } from "@/components/ui/input"
import { searchTmdb } from "@/api/client"
import { useT } from "@/i18n"
import { EmptyState, ErrorState, PageHeader, PosterArt } from "@/components/common"
import { TrackDialog } from "@/components/anime/TrackDialog"
import { BackfillDialog } from "@/components/anime/BackfillDialog"

export function SearchPage() {
  const { t, title } = useT()
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const [q, setQ] = useState(params.get("q") || "")
  const [results, setResults] = useState(null)
  const [error, setError] = useState(null)
  const [loading, setLoading] = useState(false)
  const [adding, setAdding] = useState(null)
  const [backfilling, setBackfilling] = useState(null)

  const run = async (query = q) => {
    if (!query.trim()) return
    setParams({ q: query }, { replace: true })
    setLoading(true)
    setError(null)
    try {
      setResults(await searchTmdb(query))
    } catch (e) {
      setError(e)
    } finally {
      setLoading(false)
    }
  }

  return (
    <div>
      <PageHeader title={t("nav.search")} description={t("search.subtitle")}>
        <form
          className="mt-4 flex max-w-2xl gap-2"
          onSubmit={(e) => {
            e.preventDefault()
            run()
          }}
        >
          <div className="relative flex-1">
            <Search className="absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
            <Input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("search.placeholder")} className="h-10 pl-9" data-testid="tmdb-search" />
          </div>
          <Button type="submit" className="h-10" disabled={loading}>
            {loading ? <Loader2 className="animate-spin" /> : <Search />}
            {t("search.button")}
          </Button>
        </form>
      </PageHeader>
      <div className="max-w-4xl px-6 py-5">
        {error ? (
          <ErrorState error={error} onRetry={() => run()} retrying={loading} />
        ) : results === null ? (
          <EmptyState icon={Search} title={t("search.emptyTitle")} description={t("search.emptyDesc")}>
            {["芙莉蓮", "迷宮飯", "間諜家家酒"].map((x) => (
              <Button key={x} variant="outline" size="sm" onClick={() => { setQ(x); run(x) }}>{x}</Button>
            ))}
          </EmptyState>
        ) : results.length === 0 ? (
          <p className="py-16 text-center text-sm text-muted-foreground">{t("search.none", { q })}</p>
        ) : (
          <ul className="space-y-3">
            {results.map((r) => (
              <li key={r.tmdbId} className="flex gap-4 rounded-xl border bg-card p-3 shadow-sm" data-testid={`result-${r.tmdbId}`}>
                <PosterArt hue={r.hue} src={r.posterUrl} title={title(r)} className="w-20 shrink-0 rounded-md" />
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <p className="font-semibold">{title(r)}</p>
                    {r.inLibrary ? <Badge variant="outline" className="border-emerald-300 text-emerald-700">{t("search.inLibrary")}</Badge> : null}
                  </div>
                  <p className="text-xs text-muted-foreground">{r.nameOriginal} · {r.firstAirYear} · TMDB {r.tmdbId}</p>
                  <p className="mt-1 line-clamp-2 text-sm text-muted-foreground">{r.overview}</p>
                  <p className="mt-1.5 text-xs text-muted-foreground">
                    {r.seasons.map((s) => t("track.seasonShort", { n: s.number, eps: s.episodeCount })).join("　")}
                  </p>
                </div>
                <div className="flex shrink-0 flex-col items-end justify-center gap-2">
                  {r.inLibrary ? (
                    <Button variant="outline" size="sm" onClick={() => navigate(`/anime/${r.inLibrary}`)}>
                      {t("search.open")}
                      <ArrowRight />
                    </Button>
                  ) : null}
                  <Button size="sm" variant={r.inLibrary ? "ghost" : "default"} onClick={() => setAdding(r)}>
                    <Plus />
                    {r.inLibrary ? t("search.addSeason") : t("search.track")}
                  </Button>
                  <Button size="sm" variant="outline" onClick={() => setBackfilling(r)} data-testid={`backfill-${r.tmdbId}`}>
                    <PackagePlus />
                    {t("backfill.button")}
                  </Button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
      <TrackDialog
        tmdb={adding}
        open={!!adding}
        onOpenChange={(o) => !o && setAdding(null)}
        onTracked={() => {
          setAdding(null)
          run()
        }}
      />
      <BackfillDialog show={backfilling} open={!!backfilling} onOpenChange={(o) => !o && setBackfilling(null)} />
    </div>
  )
}
