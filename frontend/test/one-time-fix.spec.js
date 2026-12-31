// Settings → One-time fixes, against the running app (docker compose up). A library with broken episodes can't be made on
// demand, so each state of the card comes from page.route on that one endpoint.
import { expect, test } from "@playwright/test"

const FIX = {
  id: "jellyfin", state: "idle", shows: 0, episodes: 0, doneEpisodes: 0, current: null, failedShows: [], finishedAt: null, error: null, untitledEpisodes: 0,
  brokenEpisodes: 80, brokenShows: 12,
}
const RUNNING = { ...FIX, state: "running", shows: 12, episodes: 80, doneEpisodes: 24, current: "Overgeared", brokenEpisodes: null, brokenShows: null }

async function open(page, fix) {
  await page.route("**/api/settings/one-time-fixes", (route) => route.fulfill({ json: [fix] }))
  await page.goto("/settings#fixes")
  const card = page.getByTestId("one-time-fix-jellyfin")
  await card.scrollIntoViewIfNeeded()
  return card
}

test("Fix starts the repair and the card shows how far it is", async ({ page }) => {
  await page.route("**/api/settings/one-time-fixes/jellyfin", (route) => route.fulfill({ json: RUNNING }))
  const card = await open(page, FIX)
  await expect(card).toContainText("80 episodes of 12 shows")
  await page.screenshot({ path: "test/screenshots/one-time-fix-before.png" })
  await card.getByTestId("one-time-fix-start").click()
  await expect(card).toContainText("24 of 80 episodes · now Overgeared")
  await expect(card.getByRole("progressbar")).toBeVisible()
  await expect(card.getByTestId("one-time-fix-start")).toHaveCount(0)
  await page.screenshot({ path: "test/screenshots/one-time-fix-running.png" })
})

test("a finished repair says Done, with its count and time", async ({ page }) => {
  const card = await open(page, { ...FIX, state: "done", shows: 12, episodes: 80, doneEpisodes: 80, finishedAt: "2026-12-30T14:05:00+00:00", brokenEpisodes: 0, brokenShows: 0, untitledEpisodes: 24 })
  await expect(card).toContainText("Done")
  await expect(card).toContainText("24 of AutoAnime's episodes show their file name")
  await expect(card.getByTestId("one-time-fix-look")).toBeVisible()
  await expect(card).toContainText("Jellyfin read 80 episodes of 12 shows again")
  await page.screenshot({ path: "test/screenshots/one-time-fix-done.png" })
})

test("a show that was not repaired is named, with Try again", async ({ page }) => {
  const card = await open(page, { ...FIX, state: "failed", shows: 12, episodes: 80, doneEpisodes: 77, failedShows: ["Nia Liston"], brokenEpisodes: 3, brokenShows: 1 })
  await expect(card).toContainText("Jellyfin read 77 of 80 episodes again. Not fixed: Nia Liston")
  await expect(card.getByTestId("one-time-fix-start")).toHaveText("Try again")
  await page.screenshot({ path: "test/screenshots/one-time-fix-failed.png" })
})

test("with nothing broken the button is off", async ({ page }) => {
  const card = await open(page, { ...FIX, brokenEpisodes: 0, brokenShows: 0 })
  await expect(card).toContainText("Nothing to fix.")
  await expect(card.getByTestId("one-time-fix-start")).toBeDisabled()
})
