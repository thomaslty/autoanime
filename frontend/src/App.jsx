import { Navigate, Route, Routes, useLocation } from "react-router"
import { Layout } from "@/components/Layout"
import { useAuth } from "@/auth"
import { SignInPage } from "@/pages/SignInPage"
import { SchedulePage } from "@/pages/SchedulePage"
import { LibraryPage } from "@/pages/LibraryPage"
import { AnimeDetailPage } from "@/pages/AnimeDetailPage"
import { SearchPage } from "@/pages/SearchPage"
import { RequestsPage } from "@/pages/RequestsPage"
import { CollectionPage } from "@/pages/CollectionPage"
import { DownloadsPage } from "@/pages/DownloadsPage"
import { QueuePage } from "@/pages/QueuePage"
import { SettingsPage } from "@/pages/SettingsPage"

/** Signed out with sign-in on: to the sign-in page, which brings you back here. */
function SignedIn({ children }) {
  const { signinEnabled, user } = useAuth()
  const { pathname, search } = useLocation()
  if (signinEnabled && !user) return <Navigate to={`/signin?next=${encodeURIComponent(pathname + search)}`} replace />
  return children
}

/** A page only an admin uses: a user goes to Schedule. */
function AdminRoute({ children }) {
  const { isAdmin } = useAuth()
  return isAdmin ? children : <Navigate to="/" replace />
}

export default function App() {
  return (
    <Routes>
      <Route path="/signin" element={<SignInPage />} />
      <Route
        path="*"
        element={
          <SignedIn>
            <Layout>
              <Routes>
                <Route path="/" element={<SchedulePage />} />
                <Route path="/search" element={<SearchPage />} />
                <Route path="/requests" element={<RequestsPage />} />
                <Route path="/settings" element={<SettingsPage />} />
                <Route path="/anime" element={<AdminRoute><LibraryPage /></AdminRoute>} />
                <Route path="/anime/:id" element={<AdminRoute><AnimeDetailPage /></AdminRoute>} />
                <Route path="/collections/:id" element={<AdminRoute><CollectionPage /></AdminRoute>} />
                <Route path="/downloads" element={<AdminRoute><DownloadsPage /></AdminRoute>} />
                <Route path="/queue" element={<AdminRoute><QueuePage /></AdminRoute>} />
                <Route path="*" element={<Navigate to="/" replace />} />
              </Routes>
            </Layout>
          </SignedIn>
        }
      />
    </Routes>
  )
}
