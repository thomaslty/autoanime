import { StrictMode } from "react"
import { createRoot } from "react-dom/client"
import { BrowserRouter } from "react-router"
import App from "./App.jsx"
import { I18nProvider } from "@/i18n"
import { ToastProvider } from "@/components/common"
import { getInitialLanguage, getInitialTitleLanguage, loadInitialSettings } from "@/api/client"
import "./index.css"

loadInitialSettings().then(() => createRoot(document.getElementById("root")).render(
  <StrictMode>
    <BrowserRouter>
      <I18nProvider initialLanguage={getInitialLanguage()} initialTitleLanguage={getInitialTitleLanguage()}>
        <ToastProvider>
          <App />
        </ToastProvider>
      </I18nProvider>
    </BrowserRouter>
  </StrictMode>,
))
