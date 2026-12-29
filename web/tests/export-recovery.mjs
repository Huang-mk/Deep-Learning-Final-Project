// Simulate one recoverable export response. Editing, saving and the retry use the live API.
import { chromium } from 'playwright-core'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'

const browser = await chromium.launch({
  channel: process.env.CHROME_PATH ? undefined : 'chrome',
  executablePath: process.env.CHROME_PATH,
  headless: true,
})
const errors = []
try {
  const context = await browser.newContext({
    viewport: {width: 390, height: 844}, isMobile: true, hasTouch: true,
    locale: 'zh-CN', acceptDownloads: true,
  })
  const tab = await context.newPage()
  tab.on('pageerror', err => errors.push(err.message))
  const ui = selector => tab.locator(selector)
  const text = '已校对 426'
  await tab.goto(process.env.SCANSTAR_URL || 'http://127.0.0.1:8765')
  await ui('.tool.ocr').click()
  const file = fileURLToPath(new URL('../../fixtures/generated/table-dev-01.pdf', import.meta.url))
  await ui('.drop input[type=file]').setInputFiles(file)
  const cell = ui('.cells textarea').nth(5)
  await cell.waitFor({timeout: 120000})
  await cell.fill(text)
  await tab.route('**/api/v1/tasks/*/export', async route => {
    const taskUrl = route.request().url().slice(0, -'/export'.length)
    const response = await context.request.get(taskUrl)
    assert.equal(response.status(), 200)
    const task = await response.json()
    assert(task.pages[0].blocks.some(block => block.text.includes(text) && block.edited))
    await route.fulfill({
      status: 202,
      json: {...task, status: 'failed', error: '导出中断，请重新生成。', recoverable: true},
    })
  }, {times: 1})
  await ui('.actions button.primary').click()
  await ui('.error').waitFor()
  assert.equal(await cell.inputValue(), text)
  assert.match(await ui('.work-foot').innerText(), /保留校对内容/)
  await ui('.close-task').click()
  await ui('dialog .secondary').click()
  assert.equal(await cell.inputValue(), text)
  await ui('.actions button.secondary').click()
  const [download] = await Promise.all([tab.waitForEvent('download'), ui('.actions a.secondary').click()])
  assert.equal(await download.failure(), null)
  assert((await readFile(await download.path(), 'utf8')).includes(text))
  await ui('.close-task').click()
  await ui('dialog .primary').click()
  await ui('.home').waitFor()
  assert.deepEqual(errors, [])
  console.log('Recoverable export and TXT retry OK')
} finally {
  await browser.close()
}
