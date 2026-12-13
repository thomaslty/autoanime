import { StrictMode } from "react"
import { createRoot } from "react-dom/client"
import { BrowserRouter } from "react-router"
import App from "./App.jsx"
import { I18nProvider } from "@/i18n"
import { ToastProvider } from "@/components/common"
import { AuthProvider } from "@/auth"
import { getMe } from "@/api/client"
import "./index.css"

getMe().then((me) => createRoot(document.getElementById("root")).render(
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
))
