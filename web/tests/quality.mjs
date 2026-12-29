// SCANSTAR_URL=http://127.0.0.1:8765 node tests/quality.mjs
import { chromium } from 'playwright-core'
import { strict as assert } from 'node:assert'
import { fileURLToPath } from 'node:url'
import { readFile } from 'node:fs/promises'
const url=process.env.SCANSTAR_URL || 'http://127.0.0.1:8765'
const browser=await chromium.launch({channel:'chrome',headless:true})
try {
  const page=await browser.newPage({viewport:{width:1350,height:960}})
  const failures=[]
  page.on('pageerror',e=>failures.push(e.stack || String(e)))
  page.on('response',r=>{if(r.status()>=400) failures.push(r.status()+' '+r.url())})
  async function ready() {
    await page.locator('.viewer[aria-busy=false] .sheet:not(.hidden) canvas').first().waitFor()
  }
  await page.route('**/*',route=>{
    const dest=new URL(route.request().url())
    if(['http:','https:'].includes(dest.protocol) && dest.origin!==new URL(url).origin) {
      failures.push(dest.origin)
      return route.abort()
    }
    return route.continue()
  })
  page.setDefaultTimeout(200000)
  await page.goto(url)
  await page.locator('button.tool.ocr').click()
  const choices=page.getByRole('group',{name:'识别模式'})
  assert.equal(await choices.locator('[aria-pressed=true]').textContent(),'智能')
  await choices.getByText('高精度').click()
  await page.setViewportSize({width:360,height:820})
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
  await page.setViewportSize({width:1350,height:960})
  await page.locator('button.tool.compress').click()
  await page.locator('.drop input[type=file]').setInputFiles(fileURLToPath(new URL('../../fixtures/demo.pdf', import.meta.url)))
  await ready()
  await page.locator('#size-cap').fill('800')
  await page.locator('.size-cap select').selectOption('KB')
  await page.locator('.mode-list button').first().click()
  await page.getByText('开始压缩').click()
  await page.locator('.cap-status').waitFor()
  await ready()
  console.log('default',await page.locator('.cap-status').innerText())
  await page.getByRole('button',{name:'目标大小版'}).click()
  await ready()
  assert.match(await page.locator('.cap-status').innerText(),/已达标/)
  const [dl]=await Promise.all([page.waitForEvent('download'),page.locator('a[download]').click()])
  const pdf=await readFile(await dl.path())
  assert(pdf.length<=800*1024 && pdf.toString('ascii',0,4)==='%PDF')
  console.log('download',pdf.length)
  await page.locator('.close-task').click()
  await page.getByText('确认取消').or(page.getByText('清理并返回',{exact:true}).last()).last().click()
  await page.locator('button.tool.pdf-to-word').click()
  await page.locator('input[type=file]').setInputFiles(fileURLToPath(new URL('../../reports/blind/street.pdf', import.meta.url)))
  await page.locator('a[download]').first().waitFor()
  await ready()
  console.log('Word preview ready')
  await page.getByRole('button',{name:'叠加对照'}).click()
  const slider=page.getByRole('slider',{name:/原稿和 Word/})
  await slider.waitFor()
  await page.locator('.viewer[aria-busy=false] .sheet:not(.hidden) .after').waitFor()
  await slider.press('ArrowRight')
  assert.equal(await slider.inputValue(),'51')
  assert.match(await page.locator('.layout-check').innerText(),/原稿.*Word/)
  await page.setViewportSize({width:360,height:820})
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
  await page.getByRole('button',{name:'Word 预览'}).click()
  assert.match(await page.locator('.layout-check').innerText(),/本机预览/)
  console.log('Word comparison ready')
  assert.deepEqual(failures,[])
} finally {
  await browser.close()
}
