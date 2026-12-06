// The /media status and the job waiting for it, against the running app: the screens are the mockup's, and the reason
// a job waits is shown on its row.
import { expect, test } from "@playwright/test"

const STATUS = {
  database: "ok", engine: { state: "ok", version: "libtorrent 2.1.3", listenPort: 6881 },
  library: { path: "/media", state: "ok", freeBytes: 2 * 1024 ** 4, totalBytes: 4 * 1024 ** 4 },
  downloads: { path: "/downloads", state: "ok", freeBytes: 1024 ** 4, totalBytes: 2 * 1024 ** 4 },
  tmdb: "ok", bangumi: "ok", migration: { state: "done", steps: [] }, activeDownloads: 3, failedJobs: 1,
}

const mediaRow = (page) => page.locator("div.flex.items-center.gap-2").filter({ hasText: "/media" }).first()

test("an unreachable /media shows Unreachable on the card and amber in the sidebar", async ({ page }) => {
  await page.route("**/api/events", (route) => route.fulfill({ status: 200, contentType: "text/event-stream", body: "retry: 60000\n\n" }))
  await page.route("**/api/system/status", (route) => route.fulfill({ json: { ...STATUS, library: { path: "/media", state: "unreachable" } } }))
  await page.goto("/downloads")
  await expect(page.getByText("Unreachable").first()).toBeVisible()
  await expect(mediaRow(page).locator("span.rounded-full").last()).toHaveClass(/bg-amber-500/)
  await page.screenshot({ path: "test/screenshots/media-status-unreachable.png" })
})

test("a job waiting for /media shows why it waits and its tries out of 5", async ({ page }) => {
  await page.route("**/api/events", (route) => route.fulfill({ status: 200, contentType: "text/event-stream", body: "retry: 60000\n\n" }))
  const soon = new Date(Date.now() + 60000).toISOString()
  await page.route("**/api/jobs?**", (route) => route.fulfill({ json: [{
    id: 4521, queue: "import", task: "import_episode", target: { animeId: 1, nameZh: "Test Anime", season: 1, episode: 8 },
    status: "failed", attempts: 1, maxAttempts: 5, createdAt: "2026-12-06T05:30:00Z", startedAt: "2026-12-06T05:38:12Z",
    finishedAt: null, nextRetryAt: soon, error: { code: "storage_unreachable", detail: { path: "/media" } },
  }] }))
  await page.goto("/queue")
  const row = page.getByRole("row").filter({ hasText: "tries again every minute" })
  await expect(row).toContainText("/media is unreachable; tries again every minute")
  await expect(row.getByRole("cell").filter({ hasText: /^1\/5$/ })).toHaveCount(1)
  await page.screenshot({ path: "test/screenshots/media-status-queue.png" })
})
