import { useEffect, useState } from "react"
import { Check, FileUp, Link as LinkIcon, Loader2, Magnet, Package, Rss, Search } from "lucide-react"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from "@/components/ui/alert-dialog"
import { Button } from "@/components/ui/button"
import { Badge } from "@/components/ui/badge"
import { Label } from "@/components/ui/label"
import { Textarea } from "@/components/ui/textarea"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group"
import { listEpisodeReleases, setEpisodeRelease } from "@/api/client"
import { useT } from "@/i18n"
import { ErrorState, Mono } from "@/components/common"
import { formatBytes, formatMonthDay } from "@/lib/format"
import { cn } from "@/lib/utils"

export const SOURCE_ICON = { rss: Rss, magnet: Magnet, torrent: FileUp, search: Search, collection: Package }

/** Pick another release for one episode — the old one is replaced, never added. */
export function ReleasesDialog({ episode, seasonNumber, open, onOpenChange, onChanged }) {
  const { t, language } = useT()
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [choice, setChoice] = useState(null)
  const [saving, setSaving] = useState(false)

  const load = async () => {
    setError(null)
    setData(null)
    try {
      const r = await listEpisodeReleases(episode.id)
      setData(r)
      setChoice(String(r.current))
    } catch (e) {
      setError(e)
    }
  }
  useEffect(() => {
    if (open && episode) load()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, episode?.id])

  const replaces = episode && (episode.state === "in_library" || episode.state === "downloading")
  const save = async () => {
    setSaving(true)
    try {
      const ep = await setEpisodeRelease(episode.id, { releaseId: Number(choice) })
      onChanged?.(ep)
      onOpenChange(false)
    } finally {
      setSaving(false)
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{t("releases.title", { ep: episode?.number, season: seasonNumber })}</DialogTitle>
          <DialogDescription>{t("releases.desc")}</DialogDescription>
        </DialogHeader>
        {error ? (
          <ErrorState error={error} onRetry={load} compact />
        ) : !data ? (
          <div className="flex justify-center py-10"><Loader2 className="size-5 animate-spin text-muted-foreground" /></div>
        ) : (
          <RadioGroup value={choice} onValueChange={setChoice} className="max-h-[50vh] grid-cols-1 gap-2 overflow-y-auto pr-1">
            {data.releases.map((r) => {
              const Icon = SOURCE_ICON[r.source] || Rss
              const current = r.id === data.current
              return (
                <label key={r.id} htmlFor={`rel-${r.id}`} className={cn("flex cursor-pointer gap-3 rounded-lg border p-3 hover:bg-accent/40", choice === String(r.id) && "border-primary ring-1 ring-primary")}>
                  <RadioGroupItem value={String(r.id)} id={`rel-${r.id}`} className="mt-0.5" />
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2 text-sm">
                      <span className="font-semibold">{r.group}</span>
                      {current ? <Badge className="h-5 text-[10px]">{t("releases.current")}</Badge> : null}
                      <span className="inline-flex items-center gap-1 text-xs text-muted-foreground">
                        <Icon className="size-3" />
                        {t(`releases.source.${r.source}`)}
                      </span>
                    </div>
                    <p className="mt-1 truncate font-mono text-xs text-muted-foreground" title={r.title}>{r.title}</p>
                    <p className="mt-0.5 text-xs text-muted-foreground tabular-nums">
                      {formatBytes(r.sizeBytes)} · {formatMonthDay(r.pubDate, language)} · {r.infoHash.slice(0, 8)}…
                    </p>
                  </div>
                </label>
              )
            })}
          </RadioGroup>
        )}
        {replaces && data && choice !== String(data.current) ? (
          <p className="rounded-md bg-amber-50 px-3 py-2 text-xs text-amber-900 dark:bg-amber-950 dark:text-amber-100">{t("releases.replaceWarn")}</p>
        ) : null}
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>{t("common.cancel")}</Button>
          <Button onClick={save} disabled={!data || saving || choice === String(data?.current)}>
            {saving ? <Loader2 className="animate-spin" /> : <Check />}
            {t("releases.use")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** Override one episode with a magnet link or a .torrent file. */
export function OverrideDialog({ episode, seasonNumber, open, onOpenChange, onChanged }) {
  const { t } = useT()
  const [tab, setTab] = useState("magnet")
  const [magnet, setMagnet] = useState("")
  const [file, setFile] = useState(null)
  const [error, setError] = useState(null)
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    if (open) {
      setMagnet("")
      setFile(null)
      setError(null)
      setTab("magnet")
    }
  }, [open])

  const hash = /urn:btih:([a-zA-Z0-9]{32,40})/.exec(magnet)?.[1]
  const dn = /[?&]dn=([^&]+)/.exec(magnet)?.[1]

  const save = async () => {
    setSaving(true)
    setError(null)
    try {
      const ep = await setEpisodeRelease(episode.id, tab === "magnet" ? { magnet: magnet.trim() } : { torrentFile: file })
      onChanged?.(ep)
      onOpenChange(false)
    } catch (e) {
      setError(e)
    } finally {
      setSaving(false)
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>{t("override.title", { ep: episode?.number, season: seasonNumber })}</DialogTitle>
          <DialogDescription>{t("override.desc")}</DialogDescription>
        </DialogHeader>
        <Tabs value={tab} onValueChange={setTab} className="min-w-0">
          <TabsList>
            <TabsTrigger value="magnet"><Magnet />{t("override.magnet")}</TabsTrigger>
            <TabsTrigger value="torrent"><FileUp />{t("override.torrent")}</TabsTrigger>
          </TabsList>
          <TabsContent value="magnet" className="mt-3 space-y-2">
            <Label htmlFor="magnet">{t("override.magnetLabel")}</Label>
            <Textarea
              id="magnet"
              value={magnet}
              onChange={(e) => {
                setMagnet(e.target.value)
                setError(null)
              }}
              placeholder="magnet:?xt=urn:btih:…&dn=…"
              className="min-h-24 font-mono text-xs break-all"
              aria-invalid={error?.code === "invalid_magnet" || undefined}
              data-testid="magnet-input"
            />
            {hash ? (
              <p className="flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground">
                <Check className="size-3.5 text-emerald-600" />
                {t("override.parsed")} <Mono>{hash.slice(0, 12)}…</Mono>
                {dn ? <span className="min-w-0 truncate">· {decodeURIComponent(dn.replace(/\+/g, " "))}</span> : null}
              </p>
            ) : null}
          </TabsContent>
          <TabsContent value="torrent" className="mt-3">
            <label className="flex cursor-pointer flex-col items-center justify-center gap-2 rounded-lg border-2 border-dashed p-8 text-center text-sm text-muted-foreground hover:bg-accent/40">
              <FileUp className="size-6" />
              {file ? <span className="font-medium text-foreground">{file.name}</span> : t("override.dropTorrent")}
              <input type="file" accept=".torrent" className="sr-only" onChange={(e) => setFile(e.target.files?.[0] || null)} />
            </label>
          </TabsContent>
        </Tabs>
        {error ? <p className="text-sm text-red-600">{t(`errors.${error.code}`, error.detail || {})}</p> : null}
        <p className="text-xs text-muted-foreground">{t("override.learnNote")}</p>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>{t("common.cancel")}</Button>
          <Button onClick={save} disabled={saving || (tab === "magnet" ? !magnet.trim() : !file)} data-testid="override-submit">
            {saving ? <Loader2 className="animate-spin" /> : <LinkIcon />}
            {t("override.submit")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** Generic confirm. */
export function ConfirmDialog({ open, onOpenChange, title, description, confirmLabel, destructive, onConfirm }) {
  const { t } = useT()
  const [busy, setBusy] = useState(false)
  return (
    <AlertDialog open={open} onOpenChange={onOpenChange}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>{title}</AlertDialogTitle>
          <AlertDialogDescription>{description}</AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel disabled={busy}>{t("common.cancel")}</AlertDialogCancel>
          <AlertDialogAction
            className={cn(destructive && "bg-destructive text-white hover:bg-destructive/90")}
            disabled={busy}
            onClick={async (e) => {
              e.preventDefault()
              setBusy(true)
              try {
                await onConfirm()
                onOpenChange(false)
              } finally {
                setBusy(false)
              }
            }}
          >
            {busy ? <Loader2 className="animate-spin" /> : null}
            {confirmLabel}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
