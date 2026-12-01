import { useState } from "react"
import { RotateCcw, X } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Checkbox } from "@/components/ui/checkbox"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { useT } from "@/i18n"
import { formatBytes, pad2 } from "@/lib/format"
import { cn } from "@/lib/utils"
import {
  ActionChip, FileProgress, FilterTabs, LangTag, PickBadge, QuickSettings, SubtitleSelect, SuggestionCard, isOff, useEpisodeFilters,
} from "@/components/collection/parts"

/**
 * Layout A — one table (Sonarr's manual import, plus the multi-select it lacks):
 * quick settings and the suggestion on top, then every episode as a row you can change, alone or several at once.
 */
export function VariantTable({ c, busy, anyHave, actions }) {
  const { t } = useT()
  const ready = c.state === "ready"
  const groups = useEpisodeFilters(c)
  const [filter, setFilter] = useState("all")
  const [selected, setSelected] = useState(() => new Set())
  const rows = groups[filter] || c.files
  const episodeNumbers = Array.from({ length: c.seasonEpisodes }, (_, i) => i + 1)
  const toggle = (id, on) => setSelected((s) => {
    const n = new Set(s)
    if (on) n.add(id)
    else n.delete(id)
    return n
  })
  const allOn = rows.length > 0 && rows.every((f) => selected.has(f.id))
  const bulkKinds = c.quickOptions

  const bulk = async (patch) => {
    await actions.bulk([...selected], patch)
    setSelected(new Set())
  }

  return (
    <>
      <div className="grid gap-5 xl:grid-cols-2">
        <QuickSettings c={c} busy={busy} anyHave={anyHave} onQuick={actions.quick} onReplace={actions.replace} />
        <SuggestionCard c={c} busy={busy} onUse={actions.useSuggestion} />
      </div>
      <Card className="gap-0 py-0" data-testid="collection-episodes">
        <CardHeader className="border-b px-5 py-4">
          <CardTitle className="text-base">{t("collections.episodes")} <span className="font-normal text-muted-foreground">· {t("collections.episodesN", { n: c.files.length })}</span></CardTitle>
          <CardDescription>{t("collections.episodesDescA")}</CardDescription>
          <div className="col-span-full flex flex-wrap items-center gap-2 pt-2">
            <FilterTabs groups={groups} value={filter} onChange={setFilter} />
          </div>
        </CardHeader>
        {ready && selected.size ? (
          <div className="flex flex-wrap items-center gap-2 border-b bg-sky-50 px-5 py-2 text-sm dark:bg-sky-950/40" data-testid="bulk-bar">
            <span className="font-medium">{t("collections.bulk.selected", { n: selected.size })}</span>
            <Select value="" onValueChange={(kind) => bulk({ kind })}>
              <SelectTrigger size="sm" className="h-7 w-56 bg-background text-xs" data-testid="bulk-subtitle"><SelectValue placeholder={t("collections.bulk.setSubtitle")} /></SelectTrigger>
              <SelectContent>
                <SelectItem value="__follow" className="text-xs">{t("collections.bulk.follow")}</SelectItem>
                {bulkKinds.map((k) => <SelectItem key={k.kind} value={k.kind} className="text-xs">{t(`collections.quickKind.${k.kind}`)}</SelectItem>)}
              </SelectContent>
            </Select>
            <Button size="xs" variant="outline" onClick={() => bulk({ skip: true })}>{t("collections.dontImport")}</Button>
            <Button size="xs" variant="outline" onClick={() => bulk({ skip: false })}>{t("collections.bulk.import")}</Button>
            <Button size="xs" variant="ghost" onClick={() => setSelected(new Set())}><X />{t("collections.bulk.clear")}</Button>
          </div>
        ) : null}
        <CardContent className="px-0">
          <Table>
            <TableHeader>
              <TableRow>
                {ready ? (
                  <TableHead className="w-10 pl-5">
                    <Checkbox checked={allOn} onCheckedChange={(v) => setSelected(v ? new Set(rows.map((f) => f.id)) : new Set())} aria-label={t("collections.bulk.all")} data-testid="select-all" />
                  </TableHead>
                ) : null}
                <TableHead className={cn(!ready && "pl-5")}>{t("collections.col.file")}</TableHead>
                <TableHead className="w-44">{t("collections.col.episode")}</TableHead>
                <TableHead className="w-60">{t("collections.col.subtitles")}</TableHead>
                <TableHead className="w-40">{t("collections.col.action")}</TableHead>
                {ready ? <TableHead className="w-28 pr-5">{t("collections.col.by")}</TableHead> : <TableHead className="w-72 pr-5">{t("collections.col.state")}</TableHead>}
              </TableRow>
            </TableHeader>
            <TableBody>
              {rows.map((f) => {
                const off = isOff(f)
                const changed = !!f.override
                const sub = f.options.find((o) => o.id === f.pick.id)
                return (
                  <TableRow
                    key={f.id}
                    data-state={selected.has(f.id) ? "selected" : undefined}
                    className={cn(off && "text-muted-foreground", f.conflict && "bg-red-50/60 dark:bg-red-950/30", ready && !f.pick.confirmed && "bg-amber-50/60 dark:bg-amber-950/20", f.state === "check_failed" && "bg-amber-50/60 dark:bg-amber-950/20")}
                    data-testid={`cfile-${f.episode ?? f.id}`}
                  >
                    {ready ? (
                      <TableCell className={cn("pl-5 align-top", changed && "shadow-[inset_3px_0_0_0_var(--color-sky-500)]")}>
                        <Checkbox checked={selected.has(f.id)} onCheckedChange={(v) => toggle(f.id, !!v)} aria-label={f.name} className="mt-0.5" />
                      </TableCell>
                    ) : null}
                    <TableCell className={cn("max-w-0 min-w-44 align-top", !ready && "pl-5")}>
                      <p className="truncate font-mono text-[11px]" title={f.path}>{f.name}</p>
                      <p className="text-[11px] tabular-nums text-muted-foreground">{formatBytes(f.sizeBytes)}</p>
                      {f.libraryPath && !off ? <p className="truncate text-[11px] text-muted-foreground" title={f.libraryPath}>→ {f.libraryPath.split("/").slice(-1)[0]}</p> : null}
                    </TableCell>
                    <TableCell className="max-w-44 align-top">
                      {ready ? (
                        <Select value={f.action === "skip" ? "skip" : String(f.episode)} onValueChange={(v) => actions.file(f, v === "skip" ? { skip: true } : { season: f.season, episode: Number(v) })} disabled={busy === `map-${f.id}`}>
                          <SelectTrigger size="sm" className="h-7 w-full text-xs tabular-nums" aria-label={t("collections.episodePick")}><SelectValue /></SelectTrigger>
                          <SelectContent className="max-h-72">
                            {episodeNumbers.map((n) => <SelectItem key={n} value={String(n)} className="text-xs tabular-nums">S{pad2(f.season)}E{pad2(n)}</SelectItem>)}
                            <SelectItem value="skip" className="text-xs">{t("collections.dontImport")}</SelectItem>
                          </SelectContent>
                        </Select>
                      ) : (
                        <p className="text-xs font-medium tabular-nums">{f.episode ? `S${pad2(f.season)}E${pad2(f.episode)}` : "—"}</p>
                      )}
                      {f.episodeTitle && f.action !== "skip" ? <p className="mt-0.5 truncate text-[11px] text-muted-foreground" title={f.episodeTitle}>{f.episodeTitle}</p> : null}
                      {f.conflict ? <p className="mt-0.5 text-[11px] font-medium text-red-600">{t("collections.conflict")}</p> : null}
                    </TableCell>
                    <TableCell className="align-top whitespace-normal">
                      {ready && !off ? (
                        <div className="space-y-0.5">
                          <SubtitleSelect c={c} f={f} busy={busy} onPick={(v) => actions.file(f, { subtitle: v })} />
                          {changed ? (
                            <button className="inline-flex items-center gap-1 text-[11px] text-sky-700 hover:underline dark:text-sky-300" onClick={() => actions.file(f, { subtitle: null })} data-testid={`reset-${f.id}`}>
                              <RotateCcw className="size-3" />{t("collections.reset")}
                            </button>
                          ) : !f.pick.confirmed ? (
                            <p className="text-[11px] text-amber-800 dark:text-amber-200">{t(f.pick.missing ? "collections.subs.missing" : "collections.subs.pickOne")}</p>
                          ) : null}
                        </div>
                      ) : !off ? (
                        <p className="flex items-center gap-1 text-xs">{sub ? (sub.from === "burned_in" ? t("collections.subs.picture") : sub.label) : "—"}{sub && sub.from !== "burned_in" ? <LangTag language={sub.language} /> : null}</p>
                      ) : <span className="text-xs">—</span>}
                    </TableCell>
                    <TableCell className="align-top">
                      <ActionChip action={f.action} />
                      {f.have && !off ? <p className="mt-0.5 text-[11px] text-amber-700 dark:text-amber-300">{t("collections.replaces")}</p> : null}
                    </TableCell>
                    {ready ? (
                      <TableCell className="pr-5 align-top">{!off ? <PickBadge pick={f.pick} /> : null}</TableCell>
                    ) : (
                      <TableCell className="w-80 pr-5 align-top whitespace-normal">
                        <FileProgress f={f} busy={busy} onRetry={() => actions.redo(f)} onRepick={(id) => actions.repick(f, id)} onKeep={() => actions.keep(f)} />
                      </TableCell>
                    )}
                  </TableRow>
                )
              })}
              {!rows.length ? (
                <TableRow><TableCell colSpan={6} className="py-8 text-center text-sm text-muted-foreground">{t("collections.filter.none")}</TableCell></TableRow>
              ) : null}
            </TableBody>
          </Table>
        </CardContent>
      </Card>
    </>
  )
}

