import { useState } from "react"
import { useNavigate, useSearchParams } from "react-router"
import { ChevronRight, Clock, HandHeart, Loader2, Search } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Badge } from "@/components/ui/badge"
import { Input } from "@/components/ui/input"
import { addAnime, createRequest, searchTmdb } from "@/api/client"
import { useAuth } from "@/auth"
import { useT } from "@/i18n"
import { EmptyState, ErrorState, PageHeader, PosterArt, useToast } from "@/components/common"
import { cn } from "@/lib/utils"

export function SearchPage() {
  const { t, title } = useT()
  const { isAdmin } = useAuth()
  const toast = useToast()
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const [q, setQ] = useState(params.get("q") || "")
  const [results, setResults] = useState(null)
  const [error, setError] = useState(null)
  const [loading, setLoading] = useState(false)
  const [opening, setOpening] = useState(null)
  const [requesting, setRequesting] = useState(null)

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

  // Clicking a result is picking the show, as in Sonarr: it is added (no season tracked) and its page opens.
  const open = async (r) => {
    if (r.inLibrary) return navigate(`/anime/${r.inLibrary}`)
    setOpening(r.tmdbId)
    try {
      const a = await addAnime({ tmdbId: r.tmdbId })
      navigate(`/anime/${a.animeId}?season=${a.seasonNumber}`)
    } catch (e) {
      toast({ variant: "error", title: t("search.addFailed", { name: title(r) }), description: t(`errors.${e.code || "unknown"}`, e.detail || {}) })
      setOpening(null)
    }
  }

  // A user asks for the show; the admin sees it in Requests and does the rest.
  const request = async (r) => {
    setRequesting(r.tmdbId)
    try {
      await createRequest({ tmdbId: r.tmdbId })
      setResults((list) => list.map((x) => (x.tmdbId === r.tmdbId ? { ...x, requested: true } : x)))
      toast({ variant: "success", title: t("request.sent", { name: title(r) }), description: t("request.sentDesc") })
    } catch (e) {
      toast({ variant: "error", title: t(`errors.${e.code || "unknown"}`, e.detail || {}) })
    } finally {
      setRequesting(null)
    }
  }

  return (
    <div>
      <PageHeader title={isAdmin ? t("nav.search") : t("nav.searchUser")} description={isAdmin ? t("search.subtitle") : t("search.subtitleUser")}>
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
              <li key={r.tmdbId}>
                {isAdmin ? (
                  <button
                    type="button"
                    onClick={() => open(r)}
                    disabled={opening !== null}
                    className={cn(
                      "group flex w-full gap-4 rounded-xl border bg-card p-3 text-left shadow-sm transition-all hover:border-primary/40 hover:shadow-md focus-visible:outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50 disabled:cursor-default",
                      opening !== null && opening !== r.tmdbId && "opacity-50",
                    )}
                    data-testid={`result-${r.tmdbId}`}
                  >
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
                    <div className="flex shrink-0 items-center gap-1.5 self-center pr-1 text-sm text-muted-foreground">
                      {opening === r.tmdbId ? (
                        <>
                          <Loader2 className="size-4 animate-spin" />
                          {t("search.adding")}
                        </>
                    ) : (
                      <ChevronRight className="size-5 transition-transform group-hover:translate-x-0.5 group-hover:text-foreground" />
                    )}
                  </div>
                </button>
                ) : (
                  <div className="flex w-full gap-4 rounded-xl border bg-card p-3 text-left shadow-sm" data-testid={`result-${r.tmdbId}`}>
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
                    <div className="flex shrink-0 items-center self-center pr-1">
                      {r.inLibrary ? null : r.requested ? (
                        <Badge variant="outline" className="gap-1 border-sky-300 text-sky-700 dark:text-sky-300" data-testid={`requested-${r.tmdbId}`}>
                          <Clock className="size-3" />
                          {t("request.requested")}
                        </Badge>
                      ) : (
                        <Button size="sm" onClick={() => request(r)} disabled={requesting !== null} data-testid={`request-${r.tmdbId}`}>
                          {requesting === r.tmdbId ? <Loader2 className="animate-spin" /> : <HandHeart />}
                          {t("request.button")}
                        </Button>
                      )}
                    </div>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  )
}
