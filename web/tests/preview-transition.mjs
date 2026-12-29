// Hold a real source response until the user starts compression. This covers
// teardown of a PDF.js worker whose document is still loading.
import { chromium } from 'playwright-core'
import assert from 'node:assert/strict'
import { setTimeout as delay } from 'node:timers/promises'
import { fileURLToPath } from 'node:url'

const endpoint = process.env.SCANSTAR_URL || 'http://127.0.0.1:8765'
const browser = await chromium.launch({
  channel: process.env.CHROME_PATH ? undefined : 'chrome',
  executablePath: process.env.CHROME_PATH,
  headless: true,
})
const errors = []
try {
  console.log('Chrome', browser.version())
  const account = await browser.newContext({
    locale: 'zh-CN', viewport: {width: 390, height: 844}, hasTouch: true, isMobile: true,
  })
  const other = await browser.newContext()
  const page = await account.newPage()
  page.on('pageerror', e => { errors.push(e.message); console.error(e.stack) })
  const ready = Promise.withResolvers()
  const show = Promise.withResolvers()
  const finished = Promise.withResolvers()
  await page.route('**/api/v1/tasks/*/source', async route => {
    try {
      const response = await route.fetch()
      assert.equal(response.status(), 200)
      ready.resolve(new URL(route.request().url()))
      await show.promise
      await route.fulfill({response})
      finished.resolve()
    } catch (e) {
      ready.reject(e)
      finished.reject(e)
    }
  }, {times: 1})
  await page.goto(endpoint)
  await page.locator('.tool.compress').click()
  await page.locator('.drop input[type=file]').setInputFiles(fileURLToPath(new URL('../../fixtures/demo.pdf', import.meta.url)))
  await page.locator('.compression').waitFor({timeout: 180000})
  const path = await Promise.race([
    ready.promise,
    delay(30000, null, {ref: false}).then(() => {throw Error('Original PDF did not start loading')}),
  ])
  try {
    assert.equal((await other.request.get(path.toString())).status(), 404)
    const taskUrl = path.href.slice(0, -'/source'.length)
    assert.equal((await other.request.get(taskUrl)).status(), 404)
    assert.equal((await other.request.delete(taskUrl)).status(), 404)
    assert.equal((await account.request.get(taskUrl)).status(), 200)
    console.log('Independent sessions OK')
    assert.equal(await page.locator('.viewer').getAttribute('aria-busy'), 'true')
    await page.locator('.actions .primary').click()
    await page.locator('.progress').waitFor()
    await delay(500)
  } finally {
    show.resolve()
  }
  await finished.promise
  await page.locator('.statistics').waitFor({timeout: 180000})
  await page.locator('.viewer[aria-busy="false"] .sheet:not(.hidden) canvas.after').waitFor()
  const bottom = page.locator('.mode-list button').last()
  await bottom.evaluate(el => el.scrollIntoView({block: 'center'}))
  await bottom.click()
  assert.equal(await bottom.getAttribute('aria-pressed'), 'true')
  const fits = await bottom.evaluate(el => {
    const rect = el.getBoundingClientRect()
    return rect.bottom <= document.querySelector('.compression').getBoundingClientRect().bottom
      && rect.bottom <= document.querySelector('.work-foot').getBoundingClientRect().top
      && rect.bottom <= document.querySelector('.compression .actions').getBoundingClientRect().top
  })
  assert(fits, 'The last compression option must fit above the footer and action bar')
  await page.locator('.mode-list button').nth(1).click()
  await page.screenshot({
    path:fileURLToPath(new URL('../../.runtime/ui/390-statistics.png',import.meta.url)),
    animations:'disabled',
  })
  console.log('Mobile mode selector OK')
  await page.locator('.close-task').click()
  await page.locator('dialog .primary').click()
  await page.locator('.home').waitFor()
  await delay(500)
  assert.deepEqual(errors, [])
  console.log('Deferred preview transition OK')
} finally {
  await browser.close()
}
