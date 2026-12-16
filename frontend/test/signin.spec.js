// Sign-in through the test Authentik (docker-compose.authentik.yml) and requests, against the running app with no fake
// answers: a user requests from the Schedule and Search and sets their own language, the admin adds one request and
// declines the other, the user sees both answers, a person in no group is refused, and sign out ends the session.
// Needs AUTHENTIK_TEST_PASSWORD (the three accounts' password); the stack must run with the Authentik file.
/* global process */
import { expect, test } from "@playwright/test"

const PASSWORD = process.env.AUTHENTIK_TEST_PASSWORD
const SHOT = (name) => ({ path: `test/screenshots/signin-spec-${name}.png` })

test.describe.configure({ mode: "serial" })
test.skip(!PASSWORD, "AUTHENTIK_TEST_PASSWORD is not set: run with the test Authentik")

/** The Sign in button, then Authentik's two steps; ends back in AutoAnime (or on its sign-in page when refused). */
async function signIn(page, username, path = "/") {
  await page.goto(path)
  await page.getByTestId("signin-button").click()
  await page.waitForURL(/authentik\.localhost/)
  await page.locator("input[name=uidField]").fill(username)
  await page.locator("button[type=submit]").first().click()
  await page.getByText("Not you?").waitFor()
  await page.locator("input[name=password]").fill(PASSWORD)
  await page.locator("button[type=submit]").first().click()
  await page.waitForURL((url) => url.host !== "authentik.localhost:9000")
}

/** As the admin: a Schedule tile nobody added that TMDB knows, so the admin can add it later. */
async function tileTmdbKnows(page) {
  return page.evaluate(async () => {
    const seasons = await (await fetch("/api/schedule/seasons")).json()
    const key = seasons.find((s) => s.current).key
    const { entries } = await (await fetch(`/api/schedule/${key}`)).json()
    for (const e of entries.filter((x) => !x.status.tracked && !x.status.added)) {
      const r = await fetch(`/api/schedule/entries/${e.bangumiId}/match`, { method: "POST" })
      if (r.ok && (await r.json()).candidates?.length) return { bangumiId: e.bangumiId, name: e.nameZh }
    }
    return null
  })
}

async function person(browser, username, path) {
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } })
  const page = await context.newPage()
  await signIn(page, username, path)
  return { context, page }
}

let tile = null // { bangumiId, name }: the tile anime-user requests and the admin adds

test("signed out, every page sends you to the sign-in page and the API answers 401", async ({ page, request }) => {
  await page.goto("/anime")
  await expect(page).toHaveURL(/\/signin\?next=%2Fanime/)
  await expect(page.getByTestId("signin-button")).toBeVisible()
  await page.screenshot(SHOT("01-signed-out"))
  expect((await request.get("/api/anime")).status()).toBe(401)
  expect((await request.get("/api/health")).status()).toBe(200)
})

test("a user requests a Schedule show and a Search show, sees them in My requests, and admin pages are closed", async ({ browser }) => {
  const admin = await person(browser, "anime-admin", "/")
  tile = await tileTmdbKnows(admin.page)
  await admin.context.close()
  expect(tile, "a Schedule tile that TMDB knows and nobody added").not.toBeNull()

  const { context, page } = await person(browser, "anime-user", "/")
  await expect(page).toHaveURL(/\/$/)
  // start in the app's language, whatever an earlier run left
  await page.evaluate(() => fetch("/api/auth/me", { method: "PATCH", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ language: null, titleLanguage: null }) }))
  await page.reload()
  await expect(page.locator('[data-testid^="request-"]').first()).toBeVisible({ timeout: 20000 })
  await page.screenshot(SHOT("02-user-schedule"))
  const button = page.getByTestId(`request-${tile.bangumiId}`)
  if (await button.isVisible()) {
    await button.scrollIntoViewIfNeeded()
    await button.click()
  }
  await expect(page.getByTestId(`tile-requested-${tile.bangumiId}`)).toBeVisible()
  await page.screenshot(SHOT("03-user-requested"))

  await page.goto("/search")
  await page.getByTestId("tmdb-search").fill("迷宮飯")
  await page.getByTestId("tmdb-search").press("Enter")
  const result = page.locator('[data-testid^="result-"]').first()
  await expect(result).toBeVisible({ timeout: 20000 })
  const tmdbId = (await result.getAttribute("data-testid")).replace("result-", "")
  const request = page.getByTestId(`request-${tmdbId}`)
  if (await request.isVisible()) await request.click()
  await expect(page.getByTestId(`requested-${tmdbId}`)).toBeVisible()
  await page.screenshot(SHOT("04-user-search-requested"))

  await page.goto("/requests")
  const rows = page.locator('[data-testid^="request-row-"]')
  await expect(rows.first()).toBeVisible()
  await expect(rows.filter({ hasText: "Schedule" }).first()).toBeVisible()
  await expect(rows.filter({ hasText: "Search" }).first()).toBeVisible()
  await page.screenshot(SHOT("05-user-my-requests"))

  await page.goto("/downloads")
  await expect(page).toHaveURL(/\/$/)
  const status = await page.evaluate(() => fetch("/api/downloads/1/pause", { method: "POST" }).then((r) => r.status))
  expect(status).toBe(403)
  await context.close()
})

test("a user's own language changes only their screens", async ({ browser }) => {
  const { context, page } = await person(browser, "anime-user", "/settings")
  await page.getByTestId("language-select").click()
  await page.getByRole("option", { name: "繁體中文（台灣）" }).click()
  await expect(page.getByRole("heading", { name: "設定" })).toBeVisible()
  await page.screenshot(SHOT("06-user-settings-chinese"))
  await context.close()
  const admin = await person(browser, "anime-admin", "/settings")
  await expect(admin.page.getByRole("heading", { name: "Settings" })).toBeVisible()
  await admin.context.close()
})

test("the admin adds the Schedule request through Add show and declines the Search one", async ({ browser }) => {
  const { context, page } = await person(browser, "anime-admin", "/requests")
  const rows = page.locator('[data-testid^="request-row-"]')
  await expect(rows.first()).toBeVisible()
  await page.screenshot(SHOT("07-admin-inbox"))

  const schedule = rows.filter({ hasText: "Anime User" }).filter({ hasText: tile.name }).first()
  const scheduleId = (await schedule.getAttribute("data-testid")).replace("request-row-", "")
  await page.getByTestId(`add-request-${scheduleId}`).click()
  await expect(page.getByTestId("add-show-dialog")).toBeVisible()
  const candidate = page.locator('[data-testid^="add-candidate-"]').first()
  await expect(candidate).toBeVisible({ timeout: 30000 })
  await candidate.click()
  await page.screenshot(SHOT("08-admin-add-show"))
  await page.getByTestId("add-submit").click()
  await expect(page).toHaveURL(/\/anime\/\d+/, { timeout: 60000 })

  await page.goto("/requests")
  const search = rows.filter({ hasText: "Anime User" }).filter({ hasText: "Search" }).first()
  const searchId = (await search.getAttribute("data-testid")).replace("request-row-", "")
  await page.getByTestId(`decline-request-${searchId}`).click()
  await expect(page.getByTestId(`request-row-${searchId}`)).toHaveCount(0)
  await page.getByRole("tab", { name: /Handled/ }).click()
  await expect(page.getByTestId(`request-row-${scheduleId}`)).toContainText("Added")
  await expect(page.getByTestId(`request-row-${searchId}`)).toContainText("Declined")
  await page.screenshot(SHOT("09-admin-handled"))

  await page.goto("/settings")
  await expect(page.locator("#signin")).toContainText("OIDC_ISSUER")
  await page.locator("#signin").scrollIntoViewIfNeeded()
  await page.screenshot(SHOT("10-admin-signin-card"))
  await context.close()
})

test("the user sees Added and Declined, in their own language", async ({ browser }) => {
  const { context, page } = await person(browser, "anime-user", "/requests")
  await page.getByRole("tab", { name: /已處理/ }).click()
  const rows = page.locator('[data-testid^="request-row-"]')
  await expect(rows.filter({ hasText: "已加入" }).first()).toBeVisible()
  await expect(rows.filter({ hasText: "已婉拒" }).first()).toBeVisible()
  await page.screenshot(SHOT("11-user-handled-chinese"))
  // back to the app's language, so the next run starts in English
  expect(await page.evaluate(() => fetch("/api/auth/me", { method: "PATCH", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ language: null }) }).then((r) => r.status))).toBe(200)
  await context.close()
})

test("a person in neither group is refused, and sign out ends the session", async ({ browser }) => {
  const guest = await browser.newContext({ viewport: { width: 1440, height: 900 } })
  const page = await guest.newPage()
  await signIn(page, "anime-guest", "/")
  await expect(page).toHaveURL(/error=no_access/)
  await expect(page.getByTestId("signin-notice")).toBeVisible()
  await page.screenshot(SHOT("12-guest-refused"))
  await guest.close()

  const { context, page: admin } = await person(browser, "anime-admin", "/")
  const cookie = (await context.cookies()).find((c) => c.name === "autoanime_session")
  await admin.getByTestId("user-menu").click()
  await admin.getByTestId("sign-out").click()
  await expect(admin).toHaveURL(/signed_out=1/)
  await expect(admin.getByTestId("signin-notice")).toBeVisible()
  await admin.screenshot(SHOT("13-signed-out"))
  await context.addCookies([cookie])
  expect((await admin.request.get("/api/anime")).status()).toBe(401)
  await context.close()
})
