import { useEffect, useState } from "react"
import { Check, FlaskConical, Loader2, Save, XCircle } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { saveSubgroup, testSubgroupPattern } from "@/api/client"
import { useT } from "@/i18n"
import { cn } from "@/lib/utils"

/**
 * One subgroup's name, dmhy team_id and name rule, with Test. Settings → Add group and Edit use it as it is; the
 * recognize pop-up fills it with what it read, puts what it found above the fields (children) and saves through
 * its own call (save), which ties the link too.
 */
export function SubgroupDialog({ group, onOpenChange, onSaved, save = saveSubgroup, saveLabel, title, description, children }) {
  const { t } = useT()
  const [name, setName] = useState("")
  const [pattern, setPattern] = useState("")
  const [teamId, setTeamId] = useState("")
  const [tested, setTested] = useState(null)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(null)
  useEffect(() => {
    if (group) {
      setName(group.name || "")
      setPattern(group.pattern || "")
      setTeamId(group.teamId ? String(group.teamId) : "")
      setTested(null)
      setError(null)
    }
  }, [group])
  const test = async () => {
    setBusy("test")
    setError(null)
    try {
      setTested(await testSubgroupPattern(pattern))
    } catch (e) {
      setError(e)
      setTested(null)
    } finally {
      setBusy(null)
    }
  }
  return (
    <Dialog open={!!group} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>{title || (group?.id ? t("subgroups.editTitle", { name: group.name }) : t("subgroups.addTitle"))}</DialogTitle>
          <DialogDescription>{description || t("subgroups.dialogDesc")}</DialogDescription>
        </DialogHeader>
        <div className="min-w-0 space-y-3">
          {children}
          <div className="grid gap-3 sm:grid-cols-[1fr_8rem]">
            <div className="space-y-1.5">
              <Label htmlFor="sg-name">{t("subgroups.name")}</Label>
              <Input id="sg-name" value={name} onChange={(e) => setName(e.target.value)} placeholder="桜都字幕組" />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="sg-team">dmhy team_id</Label>
              <Input id="sg-team" value={teamId} onChange={(e) => setTeamId(e.target.value.replace(/\D/g, ""))} placeholder="619" />
            </div>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="sg-pattern">{t("subgroups.pattern")}</Label>
            <div className="flex gap-2">
              <Input id="sg-pattern" value={pattern} onChange={(e) => setPattern(e.target.value)} className="font-mono text-xs" placeholder="^\[桜都字幕[组組]\]" aria-invalid={!!error || undefined} />
              <Button variant="outline" onClick={test} disabled={!pattern || busy === "test"}>
                {busy === "test" ? <Loader2 className="animate-spin" /> : <FlaskConical />}
                {t("subgroups.test")}
              </Button>
            </div>
            {error ? <p className="text-xs text-red-600">{t(`errors.${error.code}`)}</p> : <p className="text-xs text-muted-foreground">{t("subgroups.patternHint")}</p>}
          </div>
          {tested ? (
            <ul className="max-h-48 divide-y overflow-y-auto rounded-md border text-xs">
              {tested.map((r) => (
                <li key={r.title} className="flex items-center gap-2 px-3 py-1.5">
                  {r.matched ? <Check className="size-3.5 shrink-0 text-emerald-600" /> : <XCircle className="size-3.5 shrink-0 text-muted-foreground/50" />}
                  <span className={cn("min-w-0 truncate font-mono", !r.matched && "text-muted-foreground")}>{r.title}</span>
                </li>
              ))}
            </ul>
          ) : null}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>{t("common.cancel")}</Button>
          <Button
            disabled={!name.trim() || busy === "save"}
            onClick={async () => {
              setBusy("save")
              try {
                onSaved(await save({ id: group.id, name: name.trim(), pattern, teamId: teamId ? Number(teamId) : null }))
              } catch (e) {
                setError(e)
              } finally {
                setBusy(null)
              }
            }}
          >
            {busy === "save" ? <Loader2 className="animate-spin" /> : <Save />}
            {saveLabel || t("common.save")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
