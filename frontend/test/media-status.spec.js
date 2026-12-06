// The /media status, against the running app: the sidebar counts call the status at most once every 5 s however many
// torrent events arrive, and nothing says /media is unreachable while the status is still loading.
import { expect, test } from "@playwright/test"

const STATUS = {
  database: "ok", engine: { state: "ok", version: "libtorrent 2.1.3", listenPort: 6881 },
  library: { path: "/media", state: "ok", freeBytes: 2 * 1024 ** 4, totalBytes: 4 * 1024 ** 4 },
  downloads: { path: "/downloads", state: "ok", freeBytes: 1024 ** 4, totalBytes: 2 * 1024 ** 4 },
  tmdb: "ok", bangumi: "ok", migration: { state: "done", steps: [] }, activeDownloads: 3, failedJobs: 1,
}

const burst = (n) => "retry: 3000\n\n" + Array.from({ length: n }, (_, i) =>
  `data: ${JSON.stringify({ type: "torrent.updated", payload: { id: i, state: "downloading", progress: 0.5 } })}\n\n`).join("")

const mediaRow = (page) => page.locator("div.flex.items-center.gap-2").filter({ hasText: "/media" }).first()

test("50 torrent updates at once make at most one status call every 5 s", async ({ page }) => {
  let calls = 0
  await page.route("**/api/system/status", (route) => { calls += 1; route.fulfill({ json: STATUS }) })
  await page.route("**/api/events", (route) => route.fulfill({ status: 200, contentType: "text/event-stream", body: burst(50) }))
  await page.goto("/downloads")
  await expect(page.getByText("Downloads").first()).toBeVisible()
  await page.waitForTimeout(6500) // the 50 events arrive at once, and again when the stream reconnects 3 s later
  // the page's own load, the sidebar's load, then one call per 5 s for the bursts
  expect(calls).toBeLessThanOrEqual(4)
  await page.screenshot({ path: "test/screenshots/media-status-burst.png" })
})

test("while the status loads, the /media row and card say nothing about the share", async ({ page }) => {
  await page.route("**/api/events", (route) => route.fulfill({ status: 200, contentType: "text/event-stream", body: "retry: 60000\n\n" }))
  await page.route("**/api/system/status", async (route) => {
    await new Promise((r) => setTimeout(r, 3000))
    await route.fulfill({ json: STATUS })
  })
  await page.goto("/downloads")
  const card = page.locator("div").filter({ has: page.getByText("/media", { exact: true }) }).last()
  await expect(card).toContainText("—")
  await expect(page.getByText("Unreachable")).toHaveCount(0)
  const dot = mediaRow(page).locator("span.rounded-full").last()
  await expect(dot).toHaveClass(/bg-muted-foreground/)
  await page.screenshot({ path: "test/screenshots/media-status-loading.png" })
  await expect(dot).toHaveClass(/bg-emerald-500/, { timeout: 5000 })
  await page.screenshot({ path: "test/screenshots/media-status-loaded.png" })
})

test("an unreachable /media shows Unreachable on the card and amber in the sidebar", async ({ page }) => {
  await page.route("**/api/events", (route) => route.fulfill({ status: 200, contentType: "text/event-stream", body: "retry: 60000\n\n" }))
  await page.route("**/api/system/status", (route) => route.fulfill({ json: { ...STATUS, library: { path: "/media", state: "unreachable" } } }))
  await page.goto("/downloads")
  await expect(page.getByText("Unreachable").first()).toBeVisible()
  await expect(mediaRow(page).locator("span.rounded-full").last()).toHaveClass(/bg-amber-500/)
  await page.screenshot({ path: "test/screenshots/media-status-unreachable.png" })
})

test("a job waiting for /media shows its tries without a limit and why it waits", async ({ page }) => {
  await page.route("**/api/events", (route) => route.fulfill({ status: 200, contentType: "text/event-stream", body: "retry: 60000\n\n" }))
  const soon = new Date(Date.now() + 60000).toISOString()
  await page.route("**/api/jobs?**", (route) => route.fulfill({ json: [{
    id: 4521, queue: "import", task: "import_episode", target: { animeId: 1, nameZh: "Test Anime", season: 1, episode: 8 },
    status: "failed", attempts: 3, maxAttempts: null, createdAt: "2026-12-06T05:30:00Z", startedAt: "2026-12-06T05:38:12Z",
    finishedAt: null, nextRetryAt: soon, error: { code: "storage_unreachable", detail: { path: "/media" } },
  }] }))
  await page.goto("/queue")
  const row = page.getByRole("row").filter({ hasText: "tries again every minute" })
  await expect(row).toContainText("/media is unreachable; tries again every minute")
  await expect(row.getByRole("cell").filter({ hasText: /^3$/ })).toHaveCount(1)
  await expect(row).not.toContainText("3/")
  await page.screenshot({ path: "test/screenshots/media-status-queue.png" })
})
