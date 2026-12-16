import { useEffect, useState } from "react"
import {
  AlertTriangle, ArrowDown, ArrowUp, Bot, CalendarDays, Check, CheckCircle2, Copy, Cpu, Database, FlaskConical, Folder, Globe, KeyRound, Languages,
  ListOrdered, Loader2,
  Pencil, Plus, RotateCcw, Save, SlidersHorizontal, Sparkles, Trash2, Tv, WandSparkles, XCircle, Zap,
} from "lucide-react"
import { Button } from "@/components/ui/button"
import { Badge } from "@/components/ui/badge"
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Progress } from "@/components/ui/progress"
import { Switch } from "@/components/ui/switch"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs"
import {
  checkPath, deleteSubgroup, dropLegacyTables, getJellyfinLibraries, getSettings, getSystemStatus, listSubgroups, now, reorderSubgroups,
  retryMigration, testJellyfin, testLlm, testMediaTools, testScheduleSource, testTmdbKey, updateMe, updateSettings,
} from "@/api/client"
import { useAuth } from "@/auth"
import { useApi, useEvents } from "@/hooks/useApi"
import { useT } from "@/i18n"
import { messages } from "@/i18n/messages"
import { ErrorState, Mono, PageHeader, TvdbAttribution, ZhconvertCredit, useToast } from "@/components/common"
import { ConfirmDialog } from "@/components/anime/EpisodeDialogs"
import { SubgroupDialog } from "@/components/SubgroupDialog"
import { formatAgo, formatBytes, formatDateTime } from "@/lib/format"
import { cn } from "@/lib/utils"

const SECTIONS = [
  { id: "general", icon: Languages },
  { id: "signin", icon: KeyRound },
  { id: "subgroups", icon: ListOrdered },
  { id: "releases", icon: SlidersHorizontal },
  { id: "llm", icon: Bot },
  { id: "engine", icon: Zap },
  { id: "folders", icon: Folder },
  { id: "media", icon: WandSparkles },
  { id: "jellyfin", icon: Tv },
  { id: "metadata", icon: Globe },
  { id: "schedule", icon: CalendarDays },
  { id: "migration", icon: Database },
]

export function SettingsPage() {
  const { isAdmin } = useAuth()
  return isAdmin ? <AppSettingsPage /> : <PersonalSettingsPage />
}

function AppSettingsPage() {
  const { t, setLanguage } = useT()
  const toast = useToast()
  const { data: settings, error, loading, reload, setData } = useApi(getSettings, [])

  const save = async (patch, msg = t("settings.saved")) => {
    try {
      const next = await updateSettings(patch)
      setData(next)
      toast({ variant: "success", title: msg })
      return next
    } catch (e) {
      toast({ variant: "error", title: t(`errors.${e.code || "unknown"}`) })
    }
  }

  return (
    <div>
      <PageHeader title={t("nav.settings")} description={t("settings.subtitle")} />
      {loading && !settings ? (
        <div className="flex justify-center py-20"><Loader2 className="size-5 animate-spin text-muted-foreground" /></div>
      ) : error ? (
        <ErrorState error={error} onRetry={reload} />
      ) : (
        <div className="flex gap-8 px-6 py-5">
          <nav className="sticky top-4 hidden h-fit w-44 shrink-0 space-y-0.5 lg:block">
            {SECTIONS.map((s) => (
              <a key={s.id} href={`#${s.id}`} className="flex items-center gap-2 rounded-md px-2.5 py-1.5 text-sm text-muted-foreground hover:bg-accent hover:text-foreground">
                <s.icon className="size-4" />
                {t(`settings.section.${s.id}`)}
              </a>
            ))}
          </nav>
          <div className="min-w-0 max-w-3xl flex-1 space-y-5">
            <GeneralCard settings={settings} onSave={save} onLanguage={setLanguage} />
            <SigninCard settings={settings} />
            <SubgroupsCard />
            <ReleasePrefsCard settings={settings} onSave={save} />
            <LlmCard settings={settings} onSave={save} />
            <EngineCard settings={settings} onSave={save} />
            <FoldersCard settings={settings} />
            <MediaCard settings={settings} />
            <JellyfinCard settings={settings} onSave={save} />
            <MetadataCard settings={settings} />
            <ScheduleSourcesCard />
            <MigrationCard />
          </div>
        </div>
      )}
    </div>
  )
}

function Section({ id, icon: Icon, title, description, action, children }) {
  return (
    <Card id={id} className="scroll-mt-4 gap-4 py-5">
      <CardHeader className="px-5">
        <CardTitle className="flex items-center gap-2 text-base"><Icon className="size-4" />{title}</CardTitle>
        {description ? <CardDescription>{description}</CardDescription> : null}
        {action ? <CardAction>{action}</CardAction> : null}
      </CardHeader>
      <CardContent className="space-y-4 px-5">{children}</CardContent>
    </Card>
  )
}

function Row({ label, hint, children }) {
  return (
    <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
      <div className="min-w-0">
        <p className="text-sm font-medium">{label}</p>
        {hint ? <p className="text-xs text-muted-foreground">{hint}</p> : null}
      </div>
      <div className="shrink-0">{children}</div>
    </div>
  )
}

/* ---------------- A user's own settings ---------------- */

function PersonalSettingsPage() {
  const { t, language, titleLanguage, setLanguage, setTitleLanguage } = useT()
  const toast = useToast()
  const save = async (patch, msg = t("settings.saved")) => {
    try {
      await updateMe(patch)
      toast({ variant: "success", title: msg })
    } catch (e) {
      toast({ variant: "error", title: t(`errors.${e.code || "unknown"}`) })
    }
  }
  return (
    <div>
      <PageHeader title={t("nav.settings")} description={t("settings.personalSubtitle")} />
      <div className="max-w-3xl space-y-5 px-6 py-5">
        <Section id="general" icon={Languages} title={t("settings.section.general")}>
          <Row label={t("settings.language")} hint={t("settings.languageHint")}>
            <Select
              value={language}
              onValueChange={async (v) => {
                setLanguage(v)
                await save({ language: v }, messages[v].settings.saved)
              }}
            >
              <SelectTrigger className="w-44" data-testid="language-select"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="zh-TW">繁體中文（台灣）</SelectItem>
                <SelectItem value="en">English</SelectItem>
              </SelectContent>
            </Select>
          </Row>
          <Row label={t("settings.titleLanguage")} hint={t("settings.titleLanguageHint")}>
            <Select
              value={titleLanguage}
              onValueChange={async (v) => {
                setTitleLanguage(v)
                await save({ titleLanguage: v })
              }}
            >
              <SelectTrigger className="w-52" data-testid="title-language-select"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="zh-TW">繁體中文（台灣譯名）</SelectItem>
                <SelectItem value="ja">日本語（原名）</SelectItem>
                <SelectItem value="en">English</SelectItem>
              </SelectContent>
            </Select>
          </Row>
        </Section>
      </div>
    </div>
  )
}

/* ---------------- Sign-in ---------------- */

function SigninCard({ settings }) {
  const { t } = useT()
  const s = settings.signin
  const [copied, setCopied] = useState(false)
  const notSet = t("llm.apiKeyMissing")
  return (
    <Section
      id="signin"
      icon={KeyRound}
      title={t("settings.section.signin")}
      description={t("signinCard.desc")}
      action={
        <Badge
          variant="outline"
          className={cn(s.enabled ? "border-emerald-200 bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300" : "border-amber-300 bg-amber-50 text-amber-800 dark:bg-amber-950 dark:text-amber-200")}
          data-testid="signin-state"
        >
          {s.enabled ? t("signinCard.on") : t("signinCard.off")}
        </Badge>
      }
    >
      {!s.enabled ? (
        <p className="flex items-start gap-2 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900 dark:bg-amber-950 dark:text-amber-100">
          <AlertTriangle className="mt-0.5 size-3.5 shrink-0" />
          {t("signinCard.offBody")}
        </p>
      ) : null}
      <Row label={t("signinCard.issuer")} hint={t("settings.envVar", { name: "OIDC_ISSUER" })}>
        <Mono>{s.issuer || notSet}</Mono>
      </Row>
      <Row label={t("signinCard.clientId")} hint={t("settings.envVar", { name: "OIDC_CLIENT_ID" })}>
        <Mono>{s.clientId || notSet}</Mono>
      </Row>
      <Row label={t("signinCard.clientSecret")} hint={t("settings.envVar", { name: "OIDC_CLIENT_SECRET" })}>
        <Mono>{s.clientSecretSet ? "••••••••••••" : notSet}</Mono>
      </Row>
      <Row label={t("signinCard.adminGroup")} hint={t("settings.envVar", { name: "OIDC_ADMIN_GROUP" })}>
        <Mono>{s.adminGroup}</Mono>
      </Row>
      <Row label={t("signinCard.userGroup")} hint={t("settings.envVar", { name: "OIDC_USER_GROUP" })}>
        <Mono>{s.userGroup}</Mono>
      </Row>
      <Row label={t("signinCard.redirect")} hint={t("signinCard.redirectHint")}>
        {s.redirectUrl ? (
          <div className="flex items-center gap-2">
            <Mono>{s.redirectUrl}</Mono>
            <Button
              variant="outline"
              size="sm"
              data-testid="copy-redirect"
              onClick={async () => {
                try {
                  await navigator.clipboard.writeText(s.redirectUrl)
                } catch {
                  // no clipboard in this browser: the address is on screen to copy by hand
                }
                setCopied(true)
                setTimeout(() => setCopied(false), 1500)
              }}
            >
              {copied ? <Check /> : <Copy />}
              {copied ? t("signinCard.copied") : t("signinCard.copy")}
            </Button>
          </div>
        ) : (
          <Mono>{notSet}</Mono>
        )}
      </Row>
    </Section>
  )
}

function GeneralCard({ settings, onSave, onLanguage }) {
  const { t, setTitleLanguage } = useT()
  return (
    <Section id="general" icon={Languages} title={t("settings.section.general")}>
      <Row label={t("settings.language")} hint={t("settings.languageHint")}>
        <Select
          value={settings.language}
          onValueChange={async (v) => {
            onLanguage(v)
            await onSave({ language: v }, messages[v].settings.saved)
          }}
        >
          <SelectTrigger className="w-44" data-testid="language-select"><SelectValue /></SelectTrigger>
          <SelectContent>
            <SelectItem value="zh-TW">繁體中文（台灣）</SelectItem>
            <SelectItem value="en">English</SelectItem>
          </SelectContent>
        </Select>
      </Row>
      <Row label={t("settings.titleLanguage")} hint={t("settings.titleLanguageHint")}>
        <Select
          value={settings.titleLanguage}
          onValueChange={async (v) => {
            setTitleLanguage(v)
            await onSave({ titleLanguage: v })
          }}
        >
          <SelectTrigger className="w-52" data-testid="title-language-select"><SelectValue /></SelectTrigger>
          <SelectContent>
            <SelectItem value="zh-TW">繁體中文（台灣譯名）</SelectItem>
            <SelectItem value="ja">日本語（原名）</SelectItem>
            <SelectItem value="en">English</SelectItem>
          </SelectContent>
        </Select>
      </Row>
      <Row label={t("settings.lateNight")} hint={t("settings.lateNightHint")}>
        <Tabs value={settings.lateNight} onValueChange={(v) => onSave({ lateNight: v })}>
          <TabsList>
            <TabsTrigger value="same_night">{t("wall.sameNight")}</TabsTrigger>
            <TabsTrigger value="next_day">{t("wall.nextDay")}</TabsTrigger>
          </TabsList>
        </Tabs>
      </Row>
    </Section>
  )
}

/* ---------------- Subgroup priority list ---------------- */

function SubgroupsCard() {
  const { t } = useT()
  const toast = useToast()
  const { data, error, reload, setData } = useApi(listSubgroups, [])
  const [editing, setEditing] = useState(null)
  const [removing, setRemoving] = useState(null)
  const appNow = now()
  useEvents((e) => {
    if (e.type === "subgroup.learned") {
      reload({ quiet: true })
      toast({ title: t("subgroups.learnedToast", { name: e.payload.name }) })
    }
  })
  const move = async (i, dir) => {
    const ids = data.map((g) => g.id)
    ;[ids[i], ids[i + dir]] = [ids[i + dir], ids[i]]
    setData(await reorderSubgroups(ids))
  }
  return (
    <Section
      id="subgroups"
      icon={ListOrdered}
      title={t("settings.section.subgroups")}
      description={t("subgroups.desc")}
      action={<Button size="sm" variant="outline" onClick={() => setEditing({})}><Plus />{t("subgroups.add")}</Button>}
    >
      {error ? (
        <ErrorState error={error} onRetry={reload} compact />
      ) : !data ? (
        <Loader2 className="mx-auto size-5 animate-spin text-muted-foreground" />
      ) : (
        <ol className="divide-y rounded-lg border" data-testid="subgroup-list">
          {data.map((g, i) => (
            <li key={g.id} className="flex items-start gap-3 px-3 py-2.5">
              <span className="mt-0.5 flex size-6 shrink-0 items-center justify-center rounded-md bg-primary text-xs font-bold text-primary-foreground tabular-nums">{i + 1}</span>
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-semibold">{g.name}</span>
                  <SourceBadge g={g} />
                  {g.isNew ? <Badge className="h-5 bg-violet-600 text-[10px] text-white">{t("subgroups.new")}</Badge> : null}
                  {g.needsName ? (
                    <span className="inline-flex items-center gap-1 text-[11px] text-amber-700"><AlertTriangle className="size-3" />{t("subgroups.needsName")}</span>
                  ) : null}
                  {g.languages.map((l) => <Badge key={l} variant="outline" className="h-5 text-[10px]">{l}</Badge>)}
                </div>
                <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
                  {g.pattern ? <Mono className="text-[11px]">{g.pattern}</Mono> : <span>{t("subgroups.noPattern")}</span>}
                  {g.teamId ? <span>team_id {g.teamId}</span> : null}
                  {g.downloads ? <span>{t("subgroups.downloads", { n: g.downloads })}</span> : null}
                  {g.lastUsedAt ? <span>{t("subgroups.lastUsed", { ago: formatAgo(g.lastUsedAt, appNow, t) })}</span> : null}
                </p>
                {g.sample ? <p className="mt-0.5 truncate font-mono text-[11px] text-muted-foreground/80" title={g.sample}>{g.sample}</p> : null}
              </div>
              <div className="flex shrink-0 items-center gap-0.5">
                <Button variant="ghost" size="icon-sm" disabled={i === 0} onClick={() => move(i, -1)} aria-label={t("links.up")}><ArrowUp /></Button>
                <Button variant="ghost" size="icon-sm" disabled={i === data.length - 1} onClick={() => move(i, 1)} aria-label={t("links.down")}><ArrowDown /></Button>
                <Button variant="ghost" size="icon-sm" onClick={() => setEditing(g)} aria-label={t("common.edit")}><Pencil /></Button>
                <Button variant="ghost" size="icon-sm" onClick={() => setRemoving(g)} aria-label={t("common.remove")}><Trash2 /></Button>
              </div>
            </li>
          ))}
        </ol>
      )}
      <div className="grid gap-2 text-xs text-muted-foreground sm:grid-cols-2">
        <p className="flex gap-1.5"><CheckCircle2 className="mt-px size-3.5 shrink-0 text-emerald-600" />{t("subgroups.learnedExplain")}</p>
        <p className="flex gap-1.5"><FlaskConical className="mt-px size-3.5 shrink-0" />{t("subgroups.presetExplain")}</p>
      </div>
      <SubgroupDialog group={editing} onOpenChange={(o) => !o && setEditing(null)} onSaved={(list) => { setData(list); setEditing(null) }} />
      <ConfirmDialog
        open={!!removing}
        onOpenChange={(o) => !o && setRemoving(null)}
        title={t("subgroups.removeTitle", { name: removing?.name })}
        description={t("subgroups.removeDesc")}
        confirmLabel={t("common.remove")}
        destructive
        onConfirm={async () => setData(await deleteSubgroup(removing.id))}
      />
    </Section>
  )
}

function SourceBadge({ g }) {
  const { t } = useT()
  if (g.source === "learned")
    return <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300"><Check className="size-3" />{t("subgroups.source.learned")}</span>
  if (g.source === "preset")
    return <span className="rounded-full bg-muted px-2 py-0.5 text-[11px] text-muted-foreground">{t("subgroups.source.preset")}</span>
  return <span className="rounded-full bg-muted px-2 py-0.5 text-[11px] text-muted-foreground">{t("subgroups.source.manual")}</span>
}

/* ---------------- Release preferences ---------------- */

function ReleasePrefsCard({ settings, onSave }) {
  const { t } = useT()
  const rss = settings.rss
  return (
    <Section id="releases" icon={SlidersHorizontal} title={t("settings.section.releases")} description={t("prefs.desc")}>
      <Row label={t("prefs.resolution")}>
        <Select value={rss.resolution} onValueChange={(v) => onSave({ rss: { resolution: v } })}>
          <SelectTrigger className="w-32"><SelectValue /></SelectTrigger>
          <SelectContent>
            {["2160P", "1080P", "720P"].map((r) => <SelectItem key={r} value={r}>{r}</SelectItem>)}
          </SelectContent>
        </Select>
      </Row>
      <Row label={t("prefs.traditional")} hint={t("prefs.traditionalHint")}>
        <Switch checked={rss.traditionalFirst} onCheckedChange={(v) => onSave({ rss: { traditionalFirst: v } })} />
      </Row>
      <Row label={t("prefs.avc")} hint={t("prefs.avcHint")}>
        <Switch checked={rss.preferAvc} onCheckedChange={(v) => onSave({ rss: { preferAvc: v } })} />
      </Row>
      <Row label={t("prefs.interval")} hint={t("prefs.intervalHint")}>
        <Select value={String(rss.intervalMinutes)} onValueChange={(v) => onSave({ rss: { intervalMinutes: Number(v) } })}>
          <SelectTrigger className="w-32"><SelectValue /></SelectTrigger>
          <SelectContent>
            {[10, 15, 30, 60].map((m) => <SelectItem key={m} value={String(m)}>{t("time.everyMinutes", { n: m })}</SelectItem>)}
          </SelectContent>
        </Select>
      </Row>
    </Section>
  )
}

/* ---------------- LLM ---------------- */

function LlmCard({ settings, onSave }) {
  const { t } = useT()
  const llm = settings.llm
  const [testing, setTesting] = useState(false)
  const [result, setResult] = useState(null)
  const uses = ["verifyCandidates", "checkMatch", "parseTitles", "subtitleFrames", "readCollections"]
  return (
    <Section id="llm" icon={Bot} title={t("settings.section.llm")} description={t("llm.desc")}
      action={<Switch checked={llm.enabled} onCheckedChange={(v) => onSave({ llm: { enabled: v } })} aria-label={t("llm.enabled")} />}>
      <div className="grid gap-3 rounded-lg border bg-muted/30 p-3 text-xs sm:grid-cols-2">
        <div>
          <p className="mb-1.5 flex items-center gap-1.5 font-semibold"><Cpu className="size-3.5" />{t("llm.codeDoes")}</p>
          <ul className="space-y-1 text-muted-foreground">
            {[1, 2, 3, 4, 5].map((i) => <li key={i} className="flex gap-1.5"><Check className="mt-px size-3 shrink-0" />{t(`llm.code${i}`)}</li>)}
          </ul>
        </div>
        <div>
          <p className="mb-1.5 flex items-center gap-1.5 font-semibold text-violet-700 dark:text-violet-300"><Sparkles className="size-3.5" />{t("llm.llmDoes")}</p>
          <ul className="space-y-1 text-muted-foreground">
            {[1, 2, 3, 4, 5].map((i) => <li key={i} className="flex gap-1.5"><Check className="mt-px size-3 shrink-0" />{t(`llm.llm${i}`)}</li>)}
          </ul>
          <p className="mt-2 text-muted-foreground">{t("llm.never")}</p>
        </div>
      </div>
      <div className={cn("space-y-4", !llm.enabled && "pointer-events-none opacity-50")}>
        <p className="text-xs text-muted-foreground">{t("llm.fromEnv")}</p>
        <Row label={t("llm.baseUrl")} hint={t("settings.envVar", { name: "LLM_BASE_URL" })}>
          <Mono>{llm.baseUrl}</Mono>
        </Row>
        <Row label={t("llm.model")} hint={t("settings.envVar", { name: "LLM_MODEL" })}>
          <Mono>{llm.model}</Mono>
        </Row>
        <Row label={t("llm.apiKey")} hint={t("settings.envVar", { name: "LLM_API_KEY" })}>
          <div className="flex items-center gap-2">
            <Mono>{llm.apiKeySet ? "••••••••••••" : t("llm.apiKeyMissing")}</Mono>
            <Button
              variant="outline"
              onClick={async () => {
                setTesting(true)
                setResult(null)
                try {
                  setResult(await testLlm())
                } finally {
                  setTesting(false)
                }
              }}
              disabled={testing}
            >
              {testing ? <Loader2 className="animate-spin" /> : <FlaskConical />}
              {t("common.test")}
            </Button>
          </div>
        </Row>
        {result ? <p className="flex items-center gap-1.5 text-xs text-emerald-700"><CheckCircle2 className="size-3.5" />{t("llm.testOk", { model: result.model, ms: result.latencyMs })}</p> : null}
        <Row label={t("llm.onlyWhenUnsure")} hint={t("llm.onlyWhenUnsureHint")}>
          <Switch checked={llm.onlyWhenUnsure} onCheckedChange={(v) => onSave({ llm: { onlyWhenUnsure: v } })} />
        </Row>
        <div className="space-y-2">
          <p className="text-sm font-medium">{t("llm.usesTitle")}</p>
          {uses.map((u) => (
            <label key={u} className="flex items-start gap-2 text-sm">
              <Checkbox
                checked={llm.uses[u]}
                onCheckedChange={(v) => onSave({ llm: { uses: { ...llm.uses, [u]: !!v } } })}
                className="mt-0.5"
              />
              <span>
                {t(`llm.use.${u}`)}
                <span className="block text-xs text-muted-foreground">{t(`llm.useHint.${u}`)}</span>
              </span>
            </label>
          ))}
        </div>
      </div>
    </Section>
  )
}

/* ---------------- Engine + seeding ---------------- */

function EngineCard({ settings, onSave }) {
  const { t } = useT()
  const [engine, setEngine] = useState(settings.engine)
  const [seeding, setSeeding] = useState(settings.seeding)
  const dirty = JSON.stringify(engine) !== JSON.stringify(settings.engine) || JSON.stringify(seeding) !== JSON.stringify(settings.seeding)
  const num = (v) => Number(v) || 0
  return (
    <Section id="engine" icon={Zap} title={t("settings.section.engine")} description={t("engine.desc")}
      action={<Button size="sm" disabled={!dirty} onClick={() => onSave({ engine, seeding })}><Save />{t("common.save")}</Button>}>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label={t("engine.port")} value={engine.listenPort} onChange={(v) => setEngine({ ...engine, listenPort: num(v) })} />
        <Field label={t("engine.maxActive")} value={engine.maxActiveDownloads} onChange={(v) => setEngine({ ...engine, maxActiveDownloads: num(v) })} />
        <Field label={t("engine.downLimit")} value={engine.downloadLimitKbps} suffix="KB/s" hint={t("engine.zeroUnlimited")} onChange={(v) => setEngine({ ...engine, downloadLimitKbps: num(v) })} />
        <Field label={t("engine.upLimit")} value={engine.uploadLimitKbps} suffix="KB/s" hint={t("engine.zeroUnlimited")} onChange={(v) => setEngine({ ...engine, uploadLimitKbps: num(v) })} />
        <Field label={t("engine.seedRatio")} value={seeding.ratio} step="0.1" onChange={(v) => setSeeding({ ...seeding, ratio: Number(v) || 0 })} />
        <Field label={t("engine.seedDays")} value={seeding.days} suffix={t("time.daysUnit")} onChange={(v) => setSeeding({ ...seeding, days: num(v) })} />
      </div>
      <p className="text-xs text-muted-foreground">{t("engine.seedExplain", { ratio: seeding.ratio, days: seeding.days })}</p>
    </Section>
  )
}

function Field({ label, value, onChange, suffix, hint, step }) {
  return (
    <div className="space-y-1.5">
      <Label className="text-xs text-muted-foreground">{label}</Label>
      <div className="flex items-center gap-2">
        <Input type="number" step={step} value={value} onChange={(e) => onChange(e.target.value)} className="h-8" />
        {suffix ? <span className="shrink-0 text-xs text-muted-foreground">{suffix}</span> : null}
      </div>
      {hint ? <p className="text-[11px] text-muted-foreground">{hint}</p> : null}
    </div>
  )
}

/* ---------------- Folders ---------------- */

function FoldersCard({ settings }) {
  const { t } = useT()
  const [checks, setChecks] = useState({})
  const run = async (path) => {
    setChecks((c) => ({ ...c, [path]: "loading" }))
    setChecks((c) => ({ ...c, [path]: null }))
    const r = await checkPath(path)
    setChecks((c) => ({ ...c, [path]: r }))
  }
  useEffect(() => {
    run(settings.paths.downloads)
    run(settings.paths.library)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])
  return (
    <Section id="folders" icon={Folder} title={t("settings.section.folders")} description={t("folders.desc")}>
      {[
        { key: "downloads", path: settings.paths.downloads },
        { key: "library", path: settings.paths.library },
      ].map(({ key, path }) => {
        const c = checks[path]
        return (
          <div key={key} className="flex flex-wrap items-center gap-3 rounded-lg border p-3">
            <div className="min-w-0 flex-1">
              <p className="text-sm font-medium">{t(`folders.${key}`)}</p>
              <p className="text-xs text-muted-foreground">{t(`folders.${key}Hint`)}</p>
            </div>
            <Mono>{path}</Mono>
            {!c ? (
              <Loader2 className="size-4 animate-spin text-muted-foreground" />
            ) : c.ok ? (
              <span className="flex items-center gap-1 text-xs text-emerald-700"><CheckCircle2 className="size-3.5" />{t("folders.ok", { free: formatBytes(c.freeBytes) })}</span>
            ) : (
              <span className="flex items-center gap-1 text-xs text-amber-700"><AlertTriangle className="size-3.5" />{t("health.unreachable")}</span>
            )}
            <Button variant="ghost" size="sm" onClick={() => run(path)}>{t("folders.check")}</Button>
          </div>
        )
      })}
    </Section>
  )
}

/* ---------------- Media (phase 2) ---------------- */

function TestLine({ ok, children }) {
  return (
    <p className={cn("flex items-center gap-1.5 text-xs", ok ? "text-emerald-700 dark:text-emerald-400" : "text-red-600")}>
      {ok ? <CheckCircle2 className="size-3.5" /> : <XCircle className="size-3.5" />}
      {children}
    </p>
  )
}

function MediaCard({ settings }) {
  const { t } = useT()
  const m = settings.media
  const [test, setTest] = useState(null)
  return (
    <Section
      id="media"
      icon={WandSparkles}
      title={t("settings.section.media")}
      description={t("mediaCfg.desc")}
      action={
        <Button
          variant="outline"
          size="sm"
          data-testid="media-test"
          disabled={test === "loading"}
          onClick={async () => {
            setTest("loading")
            try {
              setTest(await testMediaTools())
            } catch (e) {
              setTest({ error: e.code || "unknown" })
            }
          }}
        >
          {test === "loading" ? <Loader2 className="animate-spin" /> : <FlaskConical />}
          {t("mediaCfg.testTitle")}
        </Button>
      }
    >
      {test && test !== "loading" ? (
        test.error ? (
          <TestLine ok={false}>{t(`errors.${test.error}`)}</TestLine>
        ) : (
          <div className="space-y-1 rounded-lg border bg-muted/30 p-3" data-testid="media-test-result">
            <TestLine ok={test.ffmpeg.ok}>{t("mediaCfg.ffmpegOk", { version: test.ffmpeg.version })}</TestLine>
            <TestLine ok={test.font.ok}>{t("mediaCfg.fontOk", { name: test.font.name, file: test.font.file })}</TestLine>
            <TestLine ok={test.zhconvert.ok}>{test.zhconvert.ok ? t("mediaCfg.zhOk", { ms: test.zhconvert.latencyMs, dict: test.zhconvert.dict }) : t(`errors.${test.zhconvert.code}`)}</TestLine>
          </div>
        )
      ) : null}
      <Row label={t("mediaCfg.font")} hint={`${t("mediaCfg.fontHint")} · ${t("settings.envVar", { name: "FONT_NAME" })}`}>
        <Mono>{m.font.name}</Mono>
      </Row>
      <Row label={t("mediaCfg.zh")} hint={`${t("mediaCfg.zhHint")} · ${t("settings.envVar", { name: "ZHCONVERT_URL" })}`}>
        <Mono>{m.zhconvert.url}</Mono>
      </Row>
      <Row label={t("mediaCfg.video")} hint={t("mediaCfg.videoHint")}>
        <Mono>{t("mediaCfg.videoValue")}</Mono>
      </Row>
      <Row label={t("mediaCfg.workers")} hint={t("mediaCfg.workersHint")}>
        <Mono>{t("mediaCfg.workersValue", { n: m.convertWorkers })}</Mono>
      </Row>
      <p className="text-xs text-muted-foreground">
        <ZhconvertCredit /> · {t("mediaCfg.creditHint")}
      </p>
    </Section>
  )
}

/* ---------------- Metadata ---------------- */

function JellyfinCard({ settings, onSave }) {
  const { t } = useT()
  const jf = settings.jellyfin
  const configured = Boolean(jf.url && jf.apiKeySet)
  const [test, setTest] = useState(null)
  const [libraries, setLibraries] = useState(null)
  useEffect(() => {
    if (!configured) return
    getJellyfinLibraries().then(setLibraries, (e) => setLibraries({ error: e.code || "jellyfin_unreachable" }))
  }, [configured])
  const list = Array.isArray(libraries) ? libraries : []
  const picked = list.some((l) => l.id === jf.libraryId) ? jf.libraryId : undefined
  return (
    <Section id="jellyfin" icon={Tv} title={t("settings.section.jellyfin")} description={t("jellyfin.desc", { gap: jf.reloadGapSeconds })}>
      <Row label={t("jellyfin.url")} hint={t("settings.envVar", { name: "JELLYFIN_URL" })}>
        <Mono>{jf.url || t("llm.apiKeyMissing")}</Mono>
      </Row>
      <Row label={t("jellyfin.apiKey")} hint={t("settings.envVar", { name: "JELLYFIN_API_KEY" })}>
        <div className="flex items-center gap-2">
          <Mono>{jf.apiKeySet ? "••••••••••••" : t("llm.apiKeyMissing")}</Mono>
          <Button
            variant="outline"
            data-testid="jellyfin-test"
            onClick={async () => {
              setTest("loading")
              try {
                setTest({ ok: true, ...(await testJellyfin()) })
              } catch (e) {
                setTest({ ok: false, code: e.code })
              }
            }}
            disabled={test === "loading"}
          >
            {test === "loading" ? <Loader2 className="animate-spin" /> : <FlaskConical />}
            {t("common.test")}
          </Button>
        </div>
      </Row>
      {test && test !== "loading" ? (
        test.ok ? (
          <p className="flex items-center gap-1.5 text-xs text-emerald-700"><CheckCircle2 className="size-3.5" />{t("jellyfin.ok", { name: test.serverName, version: test.version, ms: test.latencyMs })}</p>
        ) : (
          <p className="flex items-center gap-1.5 text-xs text-red-600"><XCircle className="size-3.5" />{t(`errors.${test.code}`)}</p>
        )
      ) : null}
      {configured ? (
        <Row label={t("jellyfin.library")} hint={t("jellyfin.libraryHint")}>
          {libraries?.error ? (
            <p className="flex items-center gap-1.5 text-xs text-red-600"><XCircle className="size-3.5" />{t(`errors.${libraries.error}`)}</p>
          ) : (
            <Select value={picked} onValueChange={(v) => onSave({ jellyfin: { libraryId: v === "none" ? null : v } })} disabled={!libraries}>
              <SelectTrigger className="w-56" data-testid="jellyfin-library"><SelectValue placeholder={libraries ? t("jellyfin.pick") : "…"} /></SelectTrigger>
              <SelectContent>
                {list.map((l) => (
                  <SelectItem key={l.id} value={l.id}>
                    {l.name}
                    {l.collectionType === "tvshows" || l.collectionType === "movies" ? <span className="text-muted-foreground"> · {t(`jellyfin.type.${l.collectionType}`)}</span> : null}
                  </SelectItem>
                ))}
                {jf.libraryId ? <SelectItem value="none">{t("jellyfin.none")}</SelectItem> : null}
              </SelectContent>
            </Select>
          )}
        </Row>
      ) : null}
      {configured && Array.isArray(libraries) && jf.libraryId && !picked ? (
        <p className="flex items-center gap-1.5 text-xs text-red-600"><XCircle className="size-3.5" />{t("errors.jellyfin_library_missing")}</p>
      ) : null}
      <Row label={t("jellyfin.gap")} hint={t("jellyfin.gapHint")}>
        <Mono>{t("jellyfin.gapValue", { n: jf.reloadGapSeconds })}</Mono>
      </Row>
    </Section>
  )
}

function MetadataCard({ settings }) {
  const { t } = useT()
  const [state, setState] = useState(null)
  return (
    <Section id="metadata" icon={Globe} title={t("settings.section.metadata")} description={t("metadata.desc")}>
      <Row label="TMDB API key" hint={t("settings.envVar", { name: "TMDB_API_KEY" })}>
        <div className="flex items-center gap-2">
          <Mono>{settings.metadata.tmdbApiKeySet ? "••••••••••••" : t("llm.apiKeyMissing")}</Mono>
          <Button
            variant="outline"
            onClick={async () => {
              setState("loading")
              try {
                const r = await testTmdbKey()
                setState({ ok: true, ms: r.latencyMs })
              } catch (e) {
                setState({ ok: false, code: e.code })
              }
            }}
            disabled={state === "loading"}
          >
            {state === "loading" ? <Loader2 className="animate-spin" /> : <FlaskConical />}
            {t("common.test")}
          </Button>
        </div>
      </Row>
      {state && state !== "loading" ? (
        state.ok ? (
          <p className="flex items-center gap-1.5 text-xs text-emerald-700"><CheckCircle2 className="size-3.5" />{t("metadata.ok", { ms: state.ms })}</p>
        ) : (
          <p className="flex items-center gap-1.5 text-xs text-red-600"><XCircle className="size-3.5" />{t(`errors.${state.code}`)}</p>
        )
      ) : null}
      <Row label="TheTVDB API key" hint={t("settings.envVar", { name: "TVDB_API_KEY" })}>
        <Mono>{settings.metadata.tvdbApiKeySet ? "••••••••••••" : t("llm.apiKeyMissing")}</Mono>
      </Row>
      <Row label={t("metadata.language")} hint={t("metadata.languageHint")}>
        <Badge variant="outline">zh-TW → Bangumi (OpenCC s2twp) → 原名</Badge>
      </Row>
      <Row label="Bangumi User-Agent" hint={t("metadata.uaHint")}>
        <Mono>{settings.metadata.bangumiUserAgent}</Mono>
      </Row>
      <p className="text-[11px] text-muted-foreground">{t("wall.attribution")} <TvdbAttribution /></p>
    </Section>
  )
}

/* ---------------- Schedule sources ---------------- */

// The Schedule's sites, in the order a sync tries them, and the host each one reads.
const SCHEDULE_HOSTS = { bgm_tv: "api.bgm.tv", bangumi_data: "cdn.jsdelivr.net", acgsecrets: "acgsecrets.hk", syoboi: "cal.syoboi.jp" }

function ScheduleSourcesCard() {
  const { t } = useT()
  const [state, setState] = useState({})
  const test = async (site) => {
    setState((s) => ({ ...s, [site]: "loading" }))
    try {
      const r = await testScheduleSource(site)
      setState((s) => ({ ...s, [site]: { ok: true, ms: r.latencyMs, count: r.count } }))
    } catch (e) {
      setState((s) => ({ ...s, [site]: { ok: false, code: e.code } }))
    }
  }
  return (
    <Section id="schedule" icon={CalendarDays} title={t("settings.section.schedule")} description={t("schedule.sourcesDesc")}>
      {Object.entries(SCHEDULE_HOSTS).map(([site, host], i) => {
        const s = state[site]
        return (
          <div key={site} className="space-y-1.5" data-testid={`schedule-source-${site}`}>
            <Row label={`${i + 1}. ${t(`schedule.site.${site}`)}`} hint={host}>
              <Button variant="outline" onClick={() => test(site)} disabled={s === "loading"}>
                {s === "loading" ? <Loader2 className="animate-spin" /> : <FlaskConical />}
                {t("common.test")}
              </Button>
            </Row>
            {s && s !== "loading" ? (
              s.ok ? (
                <p className="flex items-center gap-1.5 text-xs text-emerald-700"><CheckCircle2 className="size-3.5" />{t(`schedule.testOk.${site}`, { count: s.count, ms: s.ms })}</p>
              ) : (
                <p className="flex items-center gap-1.5 text-xs text-red-600"><XCircle className="size-3.5" />{t(`errors.${s.code || "unknown"}`)}</p>
              )
            ) : null}
          </div>
        )
      })}
    </Section>
  )
}

/* ---------------- Migration ---------------- */

const STEP_BADGE = {
  waiting: "bg-secondary text-secondary-foreground",
  running: "bg-blue-100 text-blue-800 dark:bg-blue-950 dark:text-blue-200",
  done: "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200",
  failed: "bg-red-100 text-red-700 dark:bg-red-950 dark:text-red-200",
}

function MigrationStep({ n, step, onChange }) {
  const { t } = useT()
  const [retrying, setRetrying] = useState(false)
  const stats =
    step.id === "autoanime"
      ? [
          { label: t("migration.series"), value: step.done },
          { label: t("migration.links"), value: step.state === "done" ? step.links : "—" },
          { label: t("migration.episodes"), value: step.state === "done" ? step.episodes.toLocaleString() : "—" },
        ]
      : [
          { label: t("migration.read"), value: step.done },
          { label: t("migration.added"), value: step.state === "done" ? step.added : "—" },
          { label: t("migration.updated"), value: step.state === "done" ? step.updated : "—" },
        ]
  return (
    <div className="space-y-3 rounded-lg border p-3" data-testid={`migration-step-${step.id}`}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="flex size-5 items-center justify-center rounded-full bg-muted text-[11px] font-semibold tabular-nums">{n}</span>
        <p className="text-sm font-semibold">{t(`migration.source.${step.id}`)}</p>
        <span className={cn("rounded-full px-2 py-0.5 text-[11px] font-medium", STEP_BADGE[step.state])}>{t(`migration.state.${step.state}`)}</span>
        <p className="w-full text-xs text-muted-foreground sm:ml-auto sm:w-auto">
          {step.url ? <Mono className="mr-1.5">{step.url}</Mono> : null}
          {t(`migration.sourceHint.${step.id}`)}
        </p>
      </div>
      {step.state === "running" ? <Progress value={(step.done / step.total) * 100} className="h-1.5" /> : null}
      {step.state === "failed" ? (
        <div className="flex flex-wrap items-center gap-3 text-xs text-red-600">
          <span className="flex items-center gap-1.5"><XCircle className="size-3.5" />{t(`errors.${step.error.code}`, step.error.detail)}</span>
          <Button
            size="xs"
            variant="outline"
            disabled={retrying}
            onClick={async () => {
              setRetrying(true)
              try {
                onChange(await retryMigration())
              } finally {
                setRetrying(false)
              }
            }}
          >
            <RotateCcw className={cn(retrying && "animate-spin")} />
            {t("banner.migrationRetryNow")}
          </Button>
        </div>
      ) : null}
      <div className="grid grid-cols-3 gap-2">
        {stats.map((x) => (
          <div key={x.label} className="rounded-md bg-muted/40 px-3 py-2">
            <p className="text-[11px] text-muted-foreground">{x.label}</p>
            <p className="text-lg font-semibold tabular-nums">{x.value}</p>
          </div>
        ))}
      </div>
    </div>
  )
}

function MigrationCard() {
  const { t, language } = useT()
  const toast = useToast()
  const { data: status, setData } = useApi(getSystemStatus, [])
  const [confirming, setConfirming] = useState(false)
  useEvents((e) => {
    if (e.type === "migration.updated") setData((s) => (s ? { ...s, migration: e.payload } : s))
  })
  const m = status?.migration
  return (
    <Section id="migration" icon={Database} title={t("settings.section.migration")} description={t("migration.desc")}>
      {!m ? (
        <Loader2 className="size-4 animate-spin text-muted-foreground" />
      ) : (
        <>
          {m.steps.map((step, i) => (
            <MigrationStep key={step.id} n={i + 1} step={step} onChange={(next) => setData((s) => ({ ...s, migration: next }))} />
          ))}
          {m.state === "done" ? (
            <p className="flex items-start gap-1.5 text-sm text-emerald-700 dark:text-emerald-400">
              <CheckCircle2 className="mt-0.5 size-4 shrink-0" />
              {t("migration.doneAt", { at: formatDateTime(m.finishedAt, language) })}
            </p>
          ) : null}
          {m.state === "done" && m.legacyTablesKept ? (
            <div className="flex flex-wrap items-center gap-3 rounded-lg border border-dashed p-3">
              <p className="min-w-0 flex-1 text-xs text-muted-foreground">{t("migration.legacyKept")}</p>
              <Button variant="outline" size="sm" onClick={() => setConfirming(true)}><Trash2 />{t("migration.dropLegacy")}</Button>
            </div>
          ) : m.state === "done" ? (
            <p className="text-xs text-muted-foreground">{t("migration.legacyDropped")}</p>
          ) : null}
        </>
      )}
      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title={t("migration.dropTitle")}
        description={t("migration.dropDesc")}
        confirmLabel={t("migration.dropLegacy")}
        destructive
        onConfirm={async () => {
          const next = await dropLegacyTables()
          setData((s) => ({ ...s, migration: next }))
          toast({ title: t("migration.dropped") })
        }}
      />
    </Section>
  )
}
