import { useEffect, useRef, useState } from "react"
import { Bot, Check, Loader2, Search, Sparkles } from "lucide-react"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { RadioGroup } from "@/components/ui/radio-group"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { findFolderByAi, findFolderByCode, matchFolder, searchTmdb } from "@/api/client"
import { useT } from "@/i18n"
import { ErrorState, useToast } from "@/components/common"
import { Candidate } from "@/components/anime/AddShowDialog"
import { folderLine, formatDate } from "@/lib/format"

const EMPTY = { data: null, error: null, loading: false }

/**
 * Which show a folder in /media is, laid out like Add show: what code found (by the id in its name, then by its title), the
 * AI's pick, and your own TMDB search. One pick across the three, and yours wins. The AI is asked by itself only when code is
 * not sure; you can search and match while it thinks.
 */
export function MatchFolderDialog({ folder, open, onOpenChange, onMatched }) {
  const { t, language, title } = useT()
  const toast = useToast()
  const [code, setCode] = useState(EMPTY)
  const [ai, setAi] = useState(EMPTY)
  const [found, setFound] = useState(EMPTY)
  const [q, setQ] = useState("")
  const [pickedValue, setPickedValue] = useState("")
  const [season, setSeason] = useState(null)
  const [saving, setSaving] = useState(false)
  const shown = useRef(0) // answers for a folder you closed are dropped

  const run = async (set, call, then) => {
    const mine = shown.current
    set({ ...EMPTY, loading: true })
    try {
      const data = await call()
      if (mine !== shown.current) return
      set({ ...EMPTY, data })
      then?.(data)
    } catch (error) {
      if (mine === shown.current) set({ ...EMPTY, error })
    }
  }

  // only fills an empty pick: what you clicked, or code's sure answer, stays
  const suggest = (section, c) => c && setPickedValue((v) => v || `${section}-${c.tmdbId}`)
  const askAi = () => run(setAi, () => findFolderByAi(folder.folder), (r) => suggest("ai", r.candidates[0]))
  const readCode = () =>
    run(setCode, () => findFolderByCode(folder.folder), (r) => {
      if (r.sure) suggest("code", r.candidates[0])
      else askAi()
    })
  const search = () => q.trim() && run(setFound, () => searchTmdb(q.trim()), (r) => suggest("search", r[0]))

  useEffect(() => {
    shown.current += 1
    if (!open || !folder) return
    setAi(EMPTY)
    setFound(EMPTY)
    setQ("")
    setPickedValue("")
    setSeason(null)
    readCode()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, folder?.folder])

  const sections = { code: code.data?.candidates || [], ai: ai.data?.candidates || [], search: found.data || [] }
  const [section, id] = pickedValue.split("-")
  const picked = sections[section]?.find((c) => String(c.tmdbId) === id)
  // asked only when files don't say their season, or say one this show does not have
  const asksSeason = picked?.seasons.length > 0
    && (folder?.noSeason > 0 || folder?.seasons.some((s) => s.number > 0 && !picked.seasons.some((p) => p.number === s.number)))
  const seasonNumber = picked?.seasons.some((s) => s.number === season) ? season : picked?.seasons[0]?.number

  const submit = async () => {
    setSaving(true)
    try {
      const r = await matchFolder({ folder: folder.folder, tmdbId: picked.tmdbId, seasonNumber: asksSeason ? seasonNumber : null })
      const name = title(picked)
      toast({
        variant: "success",
        title: r.linked ? t("unmatched.matched", { n: r.linked, name }) : t("unmatched.matchedNone", { n: r.alreadyHad, name }),
        description: r.unread ? t("unmatched.matchedUnread", { n: r.unread }) : undefined,
      })
      onMatched()
      onOpenChange(false)
    } catch (e) {
      toast({ variant: "error", title: t(`errors.${e.code || "unknown"}`, e.detail || {}) })
    } finally {
      setSaving(false)
    }
  }

  const candidate = (from, c, props = {}) => (
    <Candidate key={c.tmdbId} c={c} value={`${from}-${c.tmdbId}`} picked={pickedValue === `${from}-${c.tmdbId}`} {...props} />
  )

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="flex max-h-[90vh] flex-col gap-0 p-0 sm:max-w-3xl" data-testid="match-folder-dialog">
        <DialogHeader className="border-b px-6 pb-4 pt-5">
          <DialogTitle className="pr-6 text-lg leading-snug">{t("unmatched.title")}</DialogTitle>
          <DialogDescription className="break-words">
            {folder ? `${folder.folder} · ${folderLine(folder, t)}` : null}
          </DialogDescription>
        </DialogHeader>

        <div className="min-h-[18rem] flex-1 space-y-5 overflow-y-auto px-6 py-5">
          <RadioGroup value={pickedValue} onValueChange={setPickedValue} className="gap-5">
            <Section title={t("unmatched.code")} testId="folder-code">
              {code.loading ? (
                <Waiting>{t("unmatched.codeLooking")}</Waiting>
              ) : code.error ? (
                <ErrorState error={code.error} onRetry={readCode} compact />
              ) : code.data && !sections.code.length ? (
                <Note>{t("unmatched.codeNone")}</Note>
              ) : (
                <>
                  {code.data ? <p className="text-xs text-muted-foreground">{t(`unmatched.by.${code.data.by}`)}</p> : null}
                  {sections.code.map((c) => candidate("code", c))}
                </>
              )}
            </Section>

            <Section title={t("unmatched.ai")} testId="folder-ai">
              {ai.loading ? (
                <Waiting>{t("unmatched.aiAsking")}</Waiting>
              ) : ai.error ? (
                <ErrorState error={ai.error} onRetry={askAi} compact />
              ) : !ai.data ? (
                <Button variant="outline" size="sm" onClick={askAi} disabled={code.loading} data-testid="folder-ask-ai">
                  <Sparkles />
                  {t("unmatched.aiAsk")}
                </Button>
              ) : !sections.ai.length ? (
                <Note>{ai.data.state === "off" ? t("unmatched.aiOff") : ai.data.name ? t("unmatched.aiUnknown", { name: ai.data.name }) : t("unmatched.aiSilent")}</Note>
              ) : (
                sections.ai.map((c, i) =>
                  candidate("ai", c, i ? {} : {
                    mark: (
                      <span className="inline-flex items-center gap-1 rounded-full bg-violet-100 px-2 py-0.5 text-[11px] font-medium text-violet-800 dark:bg-violet-950 dark:text-violet-200">
                        <Sparkles className="size-3" />
                        {`${t("finder.byLlm")} ${Math.round(ai.data.confidence * 100)}%`}
                      </span>
                    ),
                    children: ai.data.reason ? (
                      <p className="mt-1.5 flex gap-1.5 rounded-md bg-violet-50 px-2 py-1.5 text-xs text-violet-900 dark:bg-violet-950 dark:text-violet-100">
                        <Bot className="mt-px size-3.5 shrink-0" />
                        {ai.data.reason}
                      </p>
                    ) : null,
                  }),
                )
              )}
            </Section>

            <Section title={t("add.searchTitle")} testId="folder-search">
              <form
                className="flex gap-2"
                onSubmit={(e) => {
                  e.preventDefault()
                  search()
                }}
              >
                <div className="relative flex-1">
                  <Search className="absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
                  <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("add.searchPlaceholder")} className="h-9 pl-9" />
                </div>
                <Button type="submit" variant="outline" className="h-9" disabled={found.loading || !q.trim()}>
                  {found.loading ? <Loader2 className="animate-spin" /> : <Search />}
                  {t("search.button")}
                </Button>
              </form>
              {found.error ? (
                <ErrorState error={found.error} onRetry={search} compact />
              ) : found.data && !found.data.length ? (
                <Note>{t("add.searchNone", { q })}</Note>
              ) : (
                sections.search.map((c) => candidate("search", c))
              )}
            </Section>
          </RadioGroup>

          {asksSeason ? (
            <div className="flex flex-wrap items-center gap-3 rounded-lg bg-muted/50 p-3">
              <Label className="text-sm">{t("add.season")}</Label>
              <Select value={String(seasonNumber)} onValueChange={(v) => setSeason(Number(v))}>
                <SelectTrigger className="h-8 w-72 bg-background" data-testid="folder-season">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {picked.seasons.map((s) => (
                    <SelectItem key={s.number} value={String(s.number)}>
                      {t("track.seasonOption", { n: s.number, eps: s.episodeCount, date: s.airDate ? formatDate(s.airDate, language) : t("anime.noDate") })}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <span className="text-xs text-amber-700 dark:text-amber-400">{folder.noSeason ? t("unmatched.seasonUnsaid") : t("unmatched.seasonOther")}</span>
            </div>
          ) : null}
        </div>

        <DialogFooter className="items-center border-t px-6 py-3.5">
          <p className="mr-auto max-w-md text-xs text-muted-foreground">{t("unmatched.note")}</p>
          <Button variant="ghost" onClick={() => onOpenChange(false)} disabled={saving}>{t("common.cancel")}</Button>
          <Button onClick={submit} disabled={!picked || saving} data-testid="folder-submit">
            {saving ? <Loader2 className="animate-spin" /> : <Check />}
            {t("unmatched.match")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function Section({ title, testId, children }) {
  return (
    <section className="min-w-0 space-y-2" data-testid={testId}>
      <h3 className="text-sm font-medium">{title}</h3>
      {children}
    </section>
  )
}

function Waiting({ children }) {
  return (
    <div className="flex items-center justify-center gap-2 rounded-lg border border-dashed py-6 text-sm text-muted-foreground">
      <Loader2 className="size-4 animate-spin" />
      {children}
    </div>
  )
}

function Note({ children }) {
  return <p className="rounded-lg border border-dashed px-4 py-4 text-center text-sm text-muted-foreground">{children}</p>
}
