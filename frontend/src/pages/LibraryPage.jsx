import { Link, useNavigate, useSearchParams } from "react-router"
import { AlertTriangle, ArrowDownToLine, CalendarDays, CheckCircle2, CircleDashed, Clapperboard, Loader2, Search, X } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { listAnime } from "@/api/client"
import { useApi, useEvents } from "@/hooks/useApi"
import { useT } from "@/i18n"
import { EmptyState, ErrorState, GridSkeleton, PageHeader, PosterArt } from "@/components/common"
import { cn } from "@/lib/utils"

/** One row per question. Year options come from the library itself. */
const ROWS = [
  { id: "airing", options: ["airing", "between", "ended", "upcoming"] },
  { id: "files", options: ["complete", "missing", "downloading"] },
  { id: "mode", options: ["auto", "manual"] },
  { id: "year", options: null },
]

const AIRING_DOT = { airing: "bg-emerald-500", between: "bg-sky-500", ended: "bg-slate-400", upcoming: "bg-violet-500" }
const FILES_DOT = { complete: "bg-emerald-500", missing: "bg-amber-500", downloading: "bg-blue-500" }

export function LibraryPage() {
  const { t } = useT()
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const picked = Object.fromEntries(ROWS.map((r) => [r.id, params.get(r.id) || "all"]))
  const q = params.get("q") || ""
  const list = useApi(() => listAnime({ ...picked, q }), [params.toString()])
  useEvents((e) => {
    if (e.type === "episode.updated") list.reload({ quiet: true })
  })

  // Filters live in the URL, so coming back from an anime keeps them.
  const setParam = (key, value) => {
    const next = new URLSearchParams(params)
    if (!value || value === "all") next.delete(key)
    else next.set(key, value)
    setParams(next, { replace: true })
  }
  const anyPicked = q || ROWS.some((r) => picked[r.id] !== "all")

  return (
    <div>
      <PageHeader
        title={t("nav.library")}
        description={t("library.subtitle")}
        actions={
          <div className="flex w-full items-center gap-2 sm:w-auto">
            <div className="relative flex-1 sm:w-56">
              <Search className="absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
              <Input value={q} onChange={(e) => setParam("q", e.target.value)} placeholder={t("library.searchPlaceholder")} className="pl-8" />
            </div>
            <Button asChild>
              <Link to="/search"><Search />{t("library.add")}</Link>
            </Button>
          </div>
        }
      />
      <div className="space-y-4 px-6 py-5">
        {list.data && list.data.total > 0 ? (
          <FilterPanel picked={picked} facets={list.data.facets} years={list.data.years} onPick={setParam} />
        ) : null}
        {list.data && list.data.total > 0 ? (
          <div className="flex items-center gap-3 text-sm text-muted-foreground">
            <span className="tabular-nums" data-testid="library-count">{t("library.showing", { n: list.data.items.length, total: list.data.total })}</span>
            {list.loading ? <Loader2 className="size-3.5 animate-spin" /> : null}
            {anyPicked ? (
              <Button variant="ghost" size="xs" onClick={() => setParams(new URLSearchParams(), { replace: true })}>
                <X />
                {t("library.clear")}
              </Button>
            ) : null}
          </div>
        ) : null}
        {list.loading && !list.data ? (
          <GridSkeleton count={12} className="grid grid-cols-2 gap-4 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 xl:grid-cols-6" item="aspect-[2/3]" />
        ) : list.error ? (
          <ErrorState error={list.error} onRetry={() => list.reload()} />
        ) : list.data.total === 0 ? (
          <EmptyState icon={Clapperboard} title={t("library.emptyTitle")} description={t("library.emptyDesc")}>
            <Button asChild><Link to="/"><CalendarDays />{t("library.goWall")}</Link></Button>
            <Button asChild variant="outline"><Link to="/search"><Search />{t("library.goSearch")}</Link></Button>
          </EmptyState>
        ) : list.data.items.length === 0 ? (
          <p className="py-16 text-center text-sm text-muted-foreground">{t("wall.noResults")}</p>
        ) : (
          <div
            className={cn("grid grid-cols-2 gap-4 transition-opacity sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 xl:grid-cols-6", list.loading && "opacity-50")}
            aria-busy={list.loading}
          >
            {list.data.items.map((a) => (
              <AnimeCard key={a.id} anime={a} onOpen={() => navigate(`/anime/${a.id}`)} />
            ))}
          </div>
        )}
      </div>
    </div>
  )
}

function FilterPanel({ picked, facets, years, onPick }) {
  const { t } = useT()
  const label = (row, value) =>
    value === "all"
      ? t("library.all")
      : row === "airing"
        ? t(`airing.${value}`)
        : row === "year"
          ? value === "older" ? t("library.older") : value
          : t(`library.${row}.${value}`)
  const dot = (row, value) => (row === "airing" ? AIRING_DOT[value] : row === "files" ? FILES_DOT[value] : null)
  return (
    <div className="divide-y rounded-xl border bg-muted/40" data-testid="library-filters">
      {ROWS.map((row) => {
        const options = ["all", ...(row.options || years)]
        const counts = facets[row.id] || {}
        return (
          <div key={row.id} className="flex items-center gap-2 px-2 py-1.5">
            <span className="w-16 shrink-0 pl-1 text-xs font-medium text-muted-foreground">{t(`library.row.${row.id}`)}</span>
            <div className="flex min-w-0 flex-1 gap-1 overflow-x-auto">
              {options.map((value) => {
                const active = picked[row.id] === value
                const n = counts[value] || 0
                return (
                  <button
                    key={value}
                    type="button"
                    aria-pressed={active}
                    onClick={() => onPick(row.id, active && value !== "all" ? "all" : value)}
                    className={cn(
                      "inline-flex shrink-0 items-center gap-1.5 rounded-md px-2.5 py-1 text-sm transition-colors",
                      active ? "bg-background font-semibold text-foreground shadow-sm ring-1 ring-border" : "text-muted-foreground hover:bg-background/70 hover:text-foreground",
                      !active && value !== "all" && n === 0 && "opacity-45",
                    )}
                    data-testid={`filter-${row.id}-${value}`}
                  >
                    {dot(row.id, value) ? <span className={cn("size-1.5 rounded-full", dot(row.id, value))} /> : null}
                    {label(row.id, value)}
                    <span className="text-xs font-normal tabular-nums text-muted-foreground">{n}</span>
                  </button>
                )
              })}
            </div>
          </div>
        )
      })}
    </div>
  )
}

function AnimeCard({ anime: a, onOpen }) {
  const { t, title } = useT()
  const f = a.files
  const fileLine = a.trackedCount === 0 ? (
    <span className="inline-flex items-center gap-1 text-muted-foreground"><CircleDashed className="size-3" />{t("library.fileLine.untracked")}</span>
  ) : !f.state ? (
    <span className="inline-flex items-center gap-1 text-muted-foreground"><CircleDashed className="size-3" />{t("library.fileLine.none")}</span>
  ) : f.state === "complete" ? (
    <span className="inline-flex items-center gap-1 text-emerald-700 dark:text-emerald-400"><CheckCircle2 className="size-3" />{t("library.fileLine.complete", f)}</span>
  ) : f.state === "missing" ? (
    <span className="inline-flex items-center gap-1 font-medium text-amber-700 dark:text-amber-400"><AlertTriangle className="size-3" />{t("library.fileLine.missing", f)}</span>
  ) : (
    <span className="inline-flex items-center gap-1 text-blue-700 dark:text-blue-400"><ArrowDownToLine className="size-3" />{t("library.fileLine.downloading", f)}</span>
  )
  return (
    <button
      onClick={onOpen}
      className="group overflow-hidden rounded-xl border bg-card text-left shadow-sm transition-shadow hover:shadow-md"
      data-testid={`anime-card-${a.id}`}
    >
      <PosterArt hue={a.hue} src={a.posterUrl} title={title(a)} className="transition-transform duration-300 group-hover:scale-[1.03]">
        {a.summary.attention ? (
          <span className="absolute left-2 top-2 inline-flex items-center gap-1 rounded bg-amber-500 px-1.5 py-0.5 text-[11px] font-semibold text-amber-950">
            <AlertTriangle className="size-3" />
            {t(`attention.${a.summary.attention.code}`, a.summary.attention.detail || {})}
          </span>
        ) : a.summary.downloading ? (
          <span className="absolute left-2 top-2 inline-flex items-center gap-1 rounded bg-blue-500 px-1.5 py-0.5 text-[11px] font-semibold text-white">
            <ArrowDownToLine className="size-3 animate-pulse" />
            {t("wall.downloading")}
          </span>
        ) : null}
        <div className={cn("absolute bottom-0 left-0 right-0 h-1", AIRING_DOT[a.airing])} />
      </PosterArt>
      <div className="space-y-1 p-3">
        <p className="line-clamp-2 text-sm font-medium leading-snug">{title(a)}</p>
        <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <span className={cn("size-1.5 rounded-full", AIRING_DOT[a.airing])} />
          {t(`airing.${a.airing}`)} · {t(a.seasonCount === 1 ? "library.season1" : "library.seasons", { n: a.seasonCount })} · {a.year}
        </p>
        <p className="text-xs">{fileLine}</p>
      </div>
    </button>
  )
}
