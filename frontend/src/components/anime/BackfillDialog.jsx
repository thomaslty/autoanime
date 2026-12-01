import { useEffect, useRef, useState } from "react"
import { Link, useNavigate } from "react-router"
import { AlertCircle, ArrowRight, FileUp, Loader2 } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { addCollection, listCollections } from "@/api/client"
import { useT } from "@/i18n"
import { PosterArt } from "@/components/common"
import { cn } from "@/lib/utils"

const STATE_CLS = {
  reading: "bg-blue-100 text-blue-800 dark:bg-blue-950 dark:text-blue-200",
  analysing: "bg-violet-100 text-violet-800 dark:bg-violet-950 dark:text-violet-200",
  ready: "bg-amber-100 text-amber-900 dark:bg-amber-950 dark:text-amber-100",
  downloading: "bg-blue-100 text-blue-800 dark:bg-blue-950 dark:text-blue-200",
  processing: "bg-violet-100 text-violet-800 dark:bg-violet-950 dark:text-violet-200",
  done: "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200",
  failed: "bg-red-100 text-red-700 dark:bg-red-950 dark:text-red-200",
}

export function CollectionStateBadge({ state, className }) {
  const { t } = useT()
  const busy = state === "reading" || state === "analysing"
  return (
    <span className={cn("inline-flex shrink-0 items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium whitespace-nowrap", STATE_CLS[state], className)}>
      {busy ? <Loader2 className="size-3 animate-spin" /> : null}
      {t(`collections.state.${state}`)}
    </span>
  )
}

/**
 * Backfill one show from a whole-season release. `show` is where the button was pressed:
 * a search result ({ tmdbId, … }) or a schedule tile ({ bangumiId, … }).
 */
export function BackfillDialog({ show, open, onOpenChange }) {
  const { t, title } = useT()
  const navigate = useNavigate()
  const [url, setUrl] = useState("")
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const [existing, setExisting] = useState(null)
  const fileRef = useRef(null)
  const key = show ? { tmdbId: show.tmdbId ?? null, bangumiId: show.bangumiId ?? null } : null

  useEffect(() => {
    if (!open || !show) return
    setUrl("")
    setError(null)
    setExisting(null)
    let live = true
    listCollections({ tmdbId: show.tmdbId, bangumiId: show.bangumiId }).then((rows) => live && setExisting(rows)).catch(() => live && setExisting([]))
    return () => {
      live = false
    }
  }, [open, show])

  const submit = async (body) => {
    setBusy(true)
    setError(null)
    try {
      const c = await addCollection({ ...body, ...key })
      onOpenChange(false)
      navigate(`/collections/${c.id}`)
    } catch (e) {
      setError(e)
    } finally {
      setBusy(false)
    }
  }

  if (!show) return null
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-xl [&>*]:min-w-0" data-testid="backfill-dialog">
        <DialogHeader>
          <DialogTitle>{t("backfill.title")}</DialogTitle>
          <DialogDescription>{t("backfill.desc")}</DialogDescription>
        </DialogHeader>

        <div className="flex items-center gap-3 rounded-lg border bg-muted/40 p-2.5">
          <PosterArt hue={show.hue} src={show.posterUrl} title={title(show)} className="w-10 shrink-0 rounded" />
          <div className="min-w-0">
            <p className="truncate text-sm font-semibold">{title(show)}</p>
            <p className="truncate text-xs text-muted-foreground">{show.nameOriginal}</p>
          </div>
        </div>

        {existing?.length ? (
          <div className="space-y-1.5" data-testid="backfill-existing">
            <p className="text-xs font-medium text-muted-foreground">{t("backfill.already")}</p>
            {existing.map((c) => (
              <Link
                key={c.id}
                to={`/collections/${c.id}`}
                onClick={() => onOpenChange(false)}
                className="flex items-center gap-2 rounded-md border px-2.5 py-2 text-sm hover:bg-accent/50"
                data-testid={`backfill-open-${c.id}`}
              >
                <CollectionStateBadge state={c.state} />
                <span className="min-w-0 flex-1 truncate font-mono text-[11px] text-muted-foreground" title={c.title}>{c.title}</span>
                <span className="flex shrink-0 items-center gap-1 text-xs font-medium">{t("collections.open")}<ArrowRight className="size-3.5" /></span>
              </Link>
            ))}
          </div>
        ) : null}

        <form
          className="space-y-2"
          onSubmit={(e) => {
            e.preventDefault()
            if (url.trim()) submit({ url })
          }}
        >
          <Label htmlFor="collection-url">{t("collections.linkLabel")}</Label>
          <Input
            id="collection-url"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            placeholder={t("collections.placeholder")}
            className="font-mono text-xs"
            autoFocus
            aria-invalid={error ? true : undefined}
            data-testid="collection-url"
          />
          {error ? (
            <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-red-600" data-testid="collection-error">
              <AlertCircle className="size-3.5" />
              {t(`errors.${error.code || "unknown"}`, error.detail || {})}
              {error.code === "collection_exists" ? (
                <Button type="button" size="xs" variant="outline" onClick={() => { onOpenChange(false); navigate(`/collections/${error.detail.id}`) }}>
                  {t("collections.open")}
                </Button>
              ) : null}
            </p>
          ) : null}
          <input
            ref={fileRef}
            type="file"
            accept=".torrent,application/x-bittorrent"
            className="hidden"
            onChange={(e) => {
              const file = e.target.files?.[0]
              e.target.value = ""
              if (file) submit({ torrentFile: file })
            }}
          />
          <DialogFooter className="pt-3 sm:justify-between">
            <Button type="button" variant="ghost" onClick={() => fileRef.current?.click()} disabled={busy}>
              <FileUp />
              {t("collections.chooseTorrent")}
            </Button>
            <div className="flex gap-2">
              <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>{t("common.cancel")}</Button>
              <Button type="submit" disabled={!url.trim() || busy} data-testid="collection-read">
                {busy ? <Loader2 className="animate-spin" /> : <ArrowRight />}
                {t("collections.read")}
              </Button>
            </div>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
