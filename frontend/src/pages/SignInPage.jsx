import { useState } from "react"
import { Navigate, useSearchParams } from "react-router"
import { AlertCircle, CheckCircle2, Clock, Loader2, LogIn, ShieldX } from "lucide-react"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { startSignIn } from "@/api/client"
import { useAuth } from "@/auth"
import { useT } from "@/i18n"
import { TvdbAttribution } from "@/components/common"
import { cn } from "@/lib/utils"

/** Only a path on this site; anything else, like //evil.example, goes home. */
const safeNext = (value) => (value && value.startsWith("/") && !value.startsWith("//") ? value : "/")

const NOTICE = {
  signin_failed: { icon: AlertCircle, variant: "destructive" },
  no_access: { icon: ShieldX, variant: "destructive" },
  session_ended: { icon: Clock, className: "border-amber-300 bg-amber-50 text-amber-900 dark:bg-amber-950 dark:text-amber-100" },
  signed_out: { icon: CheckCircle2, className: "border-emerald-200 bg-emerald-50 text-emerald-900 dark:bg-emerald-950 dark:text-emerald-100" },
}

export function SignInPage() {
  const { t } = useT()
  const { signinEnabled, user } = useAuth()
  const [params] = useSearchParams()
  const [going, setGoing] = useState(false)
  const next = safeNext(params.get("next"))
  if (!signinEnabled || user) return <Navigate to={next} replace />

  const error = params.get("error")
  const code = NOTICE[error] ? error : params.get("signed_out") ? "signed_out" : null
  const notice = code ? NOTICE[code] : null

  return (
    <div className="flex min-h-svh flex-col items-center justify-center gap-6 bg-muted/40 px-4 py-10">
      <Card className="w-full max-w-sm gap-6 py-8 shadow-sm">
        <CardHeader className="justify-items-center gap-3 px-8 text-center">
          <img src="/favicon.svg" alt="" className="size-12" />
          <CardTitle className="text-xl">{t("signin.title")}</CardTitle>
          <CardDescription>{t("signin.body")}</CardDescription>
        </CardHeader>
        <CardContent className="space-y-4 px-8">
          {notice ? (
            <Alert variant={notice.variant} className={cn(notice.className)} data-testid="signin-notice">
              <notice.icon className="size-4" />
              <AlertDescription className={cn(!notice.variant && "text-current")}>
                {code === "signed_out" ? t("signin.signedOut") : t(`errors.${code}`)}
              </AlertDescription>
            </Alert>
          ) : null}
          <Button
            size="lg"
            className="w-full"
            disabled={going}
            data-testid="signin-button"
            onClick={async () => {
              setGoing(true)
              await startSignIn(next)
            }}
          >
            {going ? <Loader2 className="animate-spin" /> : <LogIn />}
            {going ? t("signin.going") : t("signin.button")}
          </Button>
          <p className="text-center text-xs text-muted-foreground">{t("signin.hint")}</p>
        </CardContent>
      </Card>
      <TvdbAttribution short className="text-[11px] text-muted-foreground" />
    </div>
  )
}
