// The sidebar's Backfill item, against the running app (docker compose up): it lists the backfills already made, newest
// first, follows them live, and opens one's page; starting a new one stays on the show page.
import { randomBytes } from "node:crypto"
import { expect, test } from "@playwright/test"

const SHOTS = "test/screenshots/backfill-sidebar"

const shot = async (page, name) => {
  await page.waitForTimeout(400)
  await page.screenshot({ path: `${SHOTS}/${name}.png` })
}

/** A show with a tracked season, which a backfill needs. */
async function findSeason(request) {
  const { items } = await (await request.get("/api/anime")).json()
  for (const item of items) {
    const show = await (await request.get(`/api/anime/${item.id}`)).json()
    const season = show.seasons.find((s) => s.tracked)
    if (season) return { show, season }
  }
  throw new Error("no show with a tracked season")
}

let made = []
test.afterEach(async ({ request }) => {
  for (const id of made) await request.delete(`/api/collections/${id}`)
  made = []
})

/** A backfill from a magnet nobody seeds: it stays on "Getting file list", the state with no link to it on the show page. */
async function addBackfill(request, { show, season }, name) {
  const title = `[LoliHouse] ${show.nameZh} [${name}][01-${season.episodes.length}][1080p]`
  const url = `magnet:?xt=urn:btih:${randomBytes(20).toString("hex")}&dn=${encodeURIComponent(title)}`
  const r = await request.post("/api/collections", { data: { url, tmdbId: show.tmdbId, seasonNumber: season.number } })
  expect(r.ok(), await r.text()).toBe(true)
  const c = await r.json()
  made.push(c.id)
  return c
}

test("a backfill not started yet is in the sidebar's list, opens its page, and leaves the list when removed", async ({ page, request }) => {
  const found = await findSeason(request)
  const first = await addBackfill(request, found, "first")
  await page.goto("/")
  const item = page.getByRole("link", { name: "Backfill", exact: true })
  await item.click()
  await expect(page).toHaveURL(/\/collections$/)
  const row = page.getByTestId(`backfill-row-${first.id}`)
  await expect(row).toContainText("Getting file list")
  await expect(row).toContainText(`${found.show.nameZh} · Season ${found.season.number}`)
  await expect(row).toContainText(`0/${found.season.episodes.length} in library`)
  await expect(row).toContainText(first.title)

  // one made while the list is open comes in on top, with no reload
  const second = await addBackfill(request, found, "second")
  await expect(page.locator('[data-testid^="backfill-row-"]').first()).toHaveAttribute("data-testid", `backfill-row-${second.id}`)
  await shot(page, "01-list")

  await row.click()
  await expect(page).toHaveURL(new RegExp(`/collections/${first.id}$`))
  await expect(page.getByTestId("collection-preparing")).toBeVisible()
  await expect(item).toHaveAttribute("data-active", "true")
  await shot(page, "02-opened")
  await page.getByRole("button", { name: "Back", exact: true }).click()
  await expect(page).toHaveURL(/\/collections$/)
  await expect(row).toBeVisible()

  await request.delete(`/api/collections/${first.id}`)
  await expect(row).toHaveCount(0)
  await expect(page.getByTestId(`backfill-row-${second.id}`)).toBeVisible()
  await shot(page, "03-removed")

  // Remove on its own page goes back one page, to the list, though the removal also comes in as an event
  await page.route(`**/api/collections/${second.id}`, async (route) => // Remove shows once the file list is read, which a magnet with no peers never is
    route.fulfill({ json: { ...(await (await route.fetch()).json()), state: "ready" } }))
  await page.getByTestId(`backfill-row-${second.id}`).click()
  await page.getByTestId("collection-remove").click()
  await page.getByTestId("collection-remove-confirm").click()
  await expect(page.getByTestId("collection-title")).toHaveCount(0)
  await page.waitForTimeout(1000)
  await expect(page).toHaveURL(/\/collections$/)
  await expect(page.getByTestId(`backfill-row-${second.id}`)).toHaveCount(0)
})

test("a list that failed to load comes in with the next live update", async ({ page, request }) => {
  await page.route("**/api/collections", (route) => route.fulfill({ status: 500, json: { code: "unknown", detail: {} } }))
  await page.goto("/collections")
  await expect(page.getByText("Something unexpected went wrong")).toBeVisible()
  await page.unroute("**/api/collections")
  const c = await addBackfill(request, await findSeason(request), "after a failure")
  await expect(page.getByTestId(`backfill-row-${c.id}`)).toBeVisible()
})

test("with no backfill yet, the list says where to start one", async ({ page }) => {
  await page.route("**/api/collections", (route) => route.fulfill({ json: [] }))
  await page.goto("/collections")
  await expect(page.getByText("No backfills yet")).toBeVisible()
  await expect(page.getByText("Open a show and press Backfill on its season.")).toBeVisible()
  await shot(page, "04-empty")
})
