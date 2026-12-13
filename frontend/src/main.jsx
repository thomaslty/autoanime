import { StrictMode } from "react"
import { createRoot } from "react-dom/client"
import { BrowserRouter } from "react-router"
import App from "./App.jsx"
import { I18nProvider } from "@/i18n"
import { ErrorState, ToastProvider } from "@/components/common"
import { AuthProvider } from "@/auth"
import { getMe } from "@/api/client"
import "./index.css"

const root = createRoot(document.getElementById("root"))

getMe().then(
  (me) => root.render(
    <StrictMode>
      <BrowserRouter>
        <I18nProvider initialLanguage={me.language} initialTitleLanguage={me.titleLanguage}>
          <AuthProvider me={me}>
            <ToastProvider>
              <App />
            </ToastProvider>
          </AuthProvider>
        </I18nProvider>
      </BrowserRouter>
    </StrictMode>,
  ),
  // Nobody knows who you are yet (the database restarting, the server away): say so, with Retry, and call nothing else
  (error) => root.render(
    <StrictMode>
      <I18nProvider initialLanguage="en" initialTitleLanguage="zh-TW">
        <ErrorState error={error} onRetry={() => window.location.reload()} />
      </I18nProvider>
    </StrictMode>,
  ),
)
