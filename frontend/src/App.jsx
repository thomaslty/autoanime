import { Route, Routes } from "react-router"
import { Layout } from "@/components/Layout"
import { SchedulePage } from "@/pages/SchedulePage"
import { LibraryPage } from "@/pages/LibraryPage"
import { AnimeDetailPage } from "@/pages/AnimeDetailPage"
import { SearchPage } from "@/pages/SearchPage"
import { BackfillPage } from "@/pages/BackfillPage"
import { CollectionPage } from "@/pages/CollectionPage"
import { FoldersPage } from "@/pages/FoldersPage"
import { DownloadsPage } from "@/pages/DownloadsPage"
import { QueuePage } from "@/pages/QueuePage"
import { SettingsPage } from "@/pages/SettingsPage"

export default function App() {
  return (
    <Layout>
      <Routes>
        <Route path="/" element={<SchedulePage />} />
        <Route path="/anime" element={<LibraryPage />} />
        <Route path="/anime/:id" element={<AnimeDetailPage />} />
        <Route path="/search" element={<SearchPage />} />
        <Route path="/collections" element={<BackfillPage />} />
        <Route path="/collections/:id" element={<CollectionPage />} />
        <Route path="/folders" element={<FoldersPage />} />
        <Route path="/downloads" element={<DownloadsPage />} />
        <Route path="/queue" element={<QueuePage />} />
        <Route path="/settings" element={<SettingsPage />} />
      </Routes>
    </Layout>
  )
}
