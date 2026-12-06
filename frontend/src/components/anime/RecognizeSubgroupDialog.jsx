import { useMemo, useState } from "react"
import { Bot, Check, CircleHelp, Cpu, Loader2, Sparkles } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { setLinkSubgroup } from "@/api/client"
import { useT } from "@/i18n"
import { SubgroupDialog } from "@/components/SubgroupDialog"
import { cn } from "@/lib/utils"

/**
 * The group of one RSS link, from what getLinkSubgroup read: code reads the link's matched titles, the AI only when
 * code finds no name. A group already on your list → "Use for this link". A new one → the subgroup form, filled in,
 * that adds it at the bottom of the list. Both tie the link; onSaved gets the season the save answers.
 */
export function RecognizeSubgroupDialog({ link, found, onOpenChange, onSaved }) {
  const { t } = useT()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const prefill = useMemo(() => (found && !found.onList ? { name: found.guess.name, pattern: found.guess.pattern, teamId: null } : null), [found])
  if (!link || !found) return null

  const title = t("links.recognize.title", { n: link.position })
  const description = !found.titles
    ? t("links.recognize.noTitles")
    : [t(found.fromAll ? "links.recognize.readAll" : "links.recognize.readFrom", { n: found.titles }), found.ai === "answered" ? t("links.recognize.aiRead") : ""].join(" ").trim()

  if (!found.onList) {
    return (
      <SubgroupDialog
        group={prefill}
        title={title}
        description={description}
        saveLabel={t("links.recognize.addAs", { n: found.listSize + 1 })}
        save={(body) => setLinkSubgroup(link.id, { ...body, languages: found.guess.language ? [found.guess.language] : [] })}
        onOpenChange={onOpenChange}
        onSaved={onSaved}
      >
        <Found found={found} />
      </SubgroupDialog>
    )
  }

  const use = async () => {
    setBusy(true)
    setError(null)
    try {
      onSaved(await setLinkSubgroup(link.id, { subgroupId: found.onList.id }))
    } catch (e) {
      setError(e)
    } finally {
      setBusy(false)
    }
  }
  return (
    <Dialog open onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{description}</DialogDescription>
        </DialogHeader>
        <div className="min-w-0 space-y-3">
          <Found found={found} />
          {error ? <p className="text-xs text-red-600">{t(`errors.${error.code || "unknown"}`)}</p> : null}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>{t("common.cancel")}</Button>
          <Button onClick={use} disabled={busy} data-testid="use-group">
            {busy ? <Loader2 className="animate-spin" /> : <Check />}
            {t("links.recognize.use")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** What was read: the name, who read it, a title it came from, and whether it is on your list. */
function Found({ found }) {
  const { t } = useT()
  const g = found.guess
  const you = g.decidedBy === "you"
  return (
    <div className="min-w-0 space-y-1.5 rounded-lg border bg-muted/30 p-3" data-testid="recognized">
      <div className="flex flex-wrap items-center gap-1.5">
        <span className={cn("font-semibold", !g.name && "text-muted-foreground")}>{g.name || t("links.recognize.noName")}</span>
        {g.name && g.language ? <span className="text-xs text-muted-foreground">· {g.language}</span> : null}
        <span
          className={cn(
            "ml-auto inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium",
            g.decidedBy === "llm"
              ? "bg-violet-100 text-violet-800 dark:bg-violet-950 dark:text-violet-200"
              : you
                ? "bg-amber-100 text-amber-900 dark:bg-amber-950 dark:text-amber-100"
                : "bg-muted text-muted-foreground",
          )}
        >
          {g.decidedBy === "llm" ? <Sparkles className="size-3" /> : you ? <CircleHelp className="size-3" /> : <Cpu className="size-3" />}
          {you ? t("finder.byYou") : `${t(g.decidedBy === "llm" ? "finder.byLlm" : "finder.byCode")} ${Math.round(g.confidence * 100)}%`}
        </span>
      </div>
      {g.sample ? <p className="truncate font-mono text-xs text-muted-foreground" title={g.sample}>{g.sample}</p> : null}
      {g.decidedBy === "llm" && g.reason ? (
        <p className="flex gap-1.5 rounded-md bg-violet-50 px-2 py-1.5 text-xs text-violet-900 dark:bg-violet-950 dark:text-violet-100">
          <Bot className="mt-px size-3.5 shrink-0" />
          {g.reason}
        </p>
      ) : null}
      {you ? (
        <p className="rounded-md bg-amber-50 px-2 py-1.5 text-xs text-amber-900 dark:bg-amber-950 dark:text-amber-100">
          {t(!found.titles ? "links.recognize.youEmpty" : found.ai === "off" ? "links.recognize.youOff" : "links.recognize.youSilent")}
        </p>
      ) : null}
      {found.onList ? (
        <p className="flex items-center gap-1.5 text-xs font-medium text-emerald-700 dark:text-emerald-400">
          <Check className="size-3.5" />
          {t("links.recognize.onList", { n: found.onList.position })} · {t(`subgroups.source.${found.onList.source}`)}
        </p>
      ) : (
        <p className="text-xs text-muted-foreground">{t("links.recognize.notOnList", { n: found.listSize + 1 })}</p>
      )}
    </div>
  )
}
