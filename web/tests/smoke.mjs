// Uses a fresh browser context and the local PDF fixture.
// CHROME_PATH=... SCANSTAR_URL=http://127.0.0.1:8765 node tests/smoke.mjs
import { chromium } from 'playwright-core'
import assert from 'node:assert/strict'
import { readFile, mkdir } from 'node:fs/promises'
import { resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const endpoint = process.env.SCANSTAR_URL || 'http://127.0.0.1:8765'
const localOnly = process.argv.includes('--home-only')
const edgeOnly = process.argv.includes('--edge-only')
const screens = fileURLToPath(new URL('../../.runtime/ui/', import.meta.url))
await mkdir(screens,{recursive:true})
const browser = await chromium.launch({
  channel: process.env.CHROME_PATH ? undefined : 'chrome',
  executablePath: process.env.CHROME_PATH,
  headless:true,
})

async function run(width,height,mobile) {
  const context = await browser.newContext({viewport:{width,height},isMobile:mobile,hasTouch:mobile,locale:'zh-CN',acceptDownloads:true})
  const tab = await context.newPage()
  const errors = []
  tab.on('pageerror', e=>{ errors.push(e.message); console.error('pageerror',e.message) })
  tab.on('response', res=>{ if (res.status()>=400) console.error(res.status(),res.url()) })
  tab.on('console', msg=>{ if(msg.type()==='error') console.error('console',msg.text()) })
  const ui = selector => tab.locator(selector)
  const capture = async name => {
    await tab.screenshot({path:resolve(screens,width+'-'+name+'.png'), fullPage:!mobile,animations:'disabled'})
    const overflow = await tab.evaluate(()=>document.documentElement.scrollWidth-innerWidth)
    assert(overflow<=1, name+' overflow: '+overflow)
    console.log(width+' '+name+' OK')
  }
  const ready = async expected => {
    await ui(expected+',.error').first().waitFor({timeout:240000})
    if (await ui('.error').count()) throw new Error(await ui('.error').first().innerText())
  }
  const leave = async () => {
    await ui('.close-task').click()
    await ui('dialog .primary').click()
    await ui('.home').waitFor()
  }
  const download = async selector => {
    const [file] = await Promise.all([tab.waitForEvent('download'),ui(selector).click()])
    assert.equal(await file.failure(),null)
    const bytes=await readFile(await file.path())
    assert(bytes.length>0)
    if(file.suggestedFilename().endsWith('.txt')) assert(bytes.toString('utf8').includes('ScanStar test 123'))
    if(file.suggestedFilename().endsWith('.pdf')) assert(bytes.toString('ascii',0,4)==='%PDF')
    if(file.suggestedFilename().endsWith('.docx')) assert(bytes.toString('ascii',0,2)==='PK')
  }
  if (localOnly) {
    await tab.route(endpoint+'/**', async route=>{
      const path = new URL(route.request().url()).pathname
      if (path==='/' || /^\/(assets\/[a-zA-Z_0-9.-]+|mark.svg)$/.test(path)) {
        return route.fulfill({path:fileURLToPath(new URL('../dist'+(path==='/'?'/index.html':path),import.meta.url))})
      }
      return route.abort()
    })
  }
  try {
    await tab.goto(endpoint)
    await ui('.home').waitFor()
    await capture('home')
    await ui('.tool.ocr').click()
    await ui('.unwarp input').check()
    await capture('unwarp')
    await ui('.unwarp input').uncheck()
    await ui('.tool.pdf-to-word').click()
    if (edgeOnly) {
      const upload = async name => ui('.drop input[type=file]').setInputFiles(fileURLToPath(new URL('../../fixtures/generated/'+name,import.meta.url)))
      await upload('encrypted-dev-01.pdf')
      await ui('.fallback').waitFor()
      assert((await ui('.error').innerText()).includes('加密'))
      await capture('encrypted')
      await ui('.fallback button').click()
      await ui('.tool.ocr').click()
      await upload('table-dev-01.pdf')
      await ready('.cells')
      const cell=ui('.cells textarea').nth(5)
      await cell.fill('ScanStar test 123')
      await ui('button[aria-label="下一页"]').click()
      await ui('button[aria-label="上一页"]').click()
      assert.equal(await cell.inputValue(),'ScanStar test 123')
      await cell.evaluate(el=>el.scrollIntoView({block:'center'}))
      await capture('table')
      await ui('.actions button.primary').click()
      await ready('.actions a.primary')
      await ui('.viewer[aria-label="Word 预览"][aria-busy="false"] .sheet:not(.hidden)').waitFor()
      await download('.actions a.primary')
      await capture('table-preview')
      await ui('.actions button.secondary').click()
      await ready('.actions a.secondary')
      await download('.actions a.secondary')
      await leave()
      await ui('.tool.ocr').click()
      const pending=tab.waitForResponse(r=>r.url().endsWith('/api/v1/ocr') && r.status()===202)
      await upload('scan-dev-01.pdf')
      await pending
      await tab.waitForFunction(()=>!!sessionStorage.getItem('scanstar-active-task'))
      await ui('.progress').waitFor()
      await ui('.progress button').click()
      await ui('dialog .primary').click()
      await ui('.home').waitFor({timeout:60000})
      await capture('cancel')
    } else if (!localOnly) {
      if (!mobile) {
        await ui('nav .qr').click()
        await tab.waitForFunction(()=>!!document.querySelector('.lan-disabled')||document.querySelector('.qrcode')?.naturalWidth>0)
        await capture('lan')
        await ui('.close-dialog').click()
      }
      await ui('.drop input[type=file]').setInputFiles({name:'invalid.png',mimeType:'image/png',buffer:Buffer.from('bad')})
      await ui('.error').waitFor()
      await ui('.drop input[type=file]').setInputFiles(fileURLToPath(new URL('../../fixtures/demo.pdf', import.meta.url)))
      await ready('.review')
      await ui('.viewer[aria-label="Word 预览"][aria-busy="false"] .sheet:not(.hidden)').waitFor()
      await capture('word')
      await download('.actions a.primary')
      await leave()
      await ui('.tool.compress').click()
      await ui('.drop input[type=file]').setInputFiles(fileURLToPath(new URL('../../fixtures/demo.pdf', import.meta.url)))
      await ready('.compression')
      await capture('analyze')
      await ui('.actions .primary').click()
      await ready('.statistics')
      await ui('.viewer[aria-busy="false"] .sheet:not(.hidden) canvas.after').waitFor()
      await ui('.split-control').press('ArrowRight')
      await ui('button[aria-label="下一页"]').click()
      await ui('button[aria-label="放大"]').click()
      await ui('.viewer[aria-busy="false"] .sheet:not(.hidden) canvas.after').waitFor()
      await capture('compress')
      if (mobile) {
        await ui('.statistics').evaluate(el=>el.scrollIntoView({block:'start'}))
        await capture('statistics')
      }
      await download('.actions a.primary')
      await leave()
      await ui('.tool.ocr').click()
      if (mobile) await ui('.drop input[type=file]').setInputFiles(fileURLToPath(new URL('../../fixtures/generated/photo-dev-01.jpg', import.meta.url)))
      else await ui('.drop input[type=file]').setInputFiles(fileURLToPath(new URL('../../fixtures/demo.pdf', import.meta.url)))
      await ready('.editor')
      const first = ui('.block>textarea').first()
      await first.fill('ScanStar test 123')
      await ui('.block.active button[aria-label^="定位"]').click()
      await ui('.mark.current').waitFor()
      await ui('.viewer[aria-busy="false"] .sheet:not(.hidden)').waitFor()
      await capture('locate')
      await ui('.mark.current').click()
      await first.waitFor()
      await capture('ocr')
      await ui('.editor-tools button').filter({hasText:'保存'}).click()
      await ready('.editor')
      await tab.reload()
      await ready('.editor')
      assert.equal(await first.inputValue(),'ScanStar test 123')
      if (await ui('.actions button.secondary').count()) await ui('.actions button.secondary').click()
      await ready('.actions a.secondary')
      await download('.actions a.secondary')
      await leave()
    }
    assert.deepEqual(errors,[])
  } catch(e) {
    await tab.screenshot({path:resolve(screens,width+'-failed.png'), fullPage:true})
    console.error((await ui('body').innerText()).slice(0,400))
    throw e
  } finally {
    await context.close()
  }
}

try {
  if (edgeOnly) await run(320,660,true)
  else {
    await run(1440,900,false)
    await run(390,844,true)
    if (localOnly) await run(320,660,true)
  }
} finally {
  await browser.close()
}
