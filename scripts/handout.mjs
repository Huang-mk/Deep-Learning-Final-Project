// Run on Windows from the checkout with Node and Chrome installed.
import {createRequire} from 'node:module'
import {fileURLToPath} from 'node:url'
import {mkdir} from 'node:fs/promises'
const require=createRequire(new URL('../web/package.json', import.meta.url))
const {chromium}=require('playwright-core')
const output=new URL('../reports/defense/',import.meta.url)
const preview=new URL('../.runtime/handout/',import.meta.url)
await mkdir(preview,{recursive:true})
const browser=await chromium.launch({channel:process.env.CHROME_PATH?undefined:'chrome',
  executablePath:process.env.CHROME_PATH,headless:true})
try {
  const page=await browser.newPage({viewport:{width:900,height:1200},deviceScaleFactor:.85})
  await page.emulateMedia({media:'print'})
  await page.goto(new URL('index.html',output).href,{waitUntil:'load'})
  const sizes=await page.evaluate(async()=>{
    await document.fonts.ready
    await Promise.all([...document.images].map(im=>im.decode()))
    return [...document.querySelectorAll('section')].map(s=>{
      const rect=s.getBoundingClientRect()
      const foot=s.querySelector('footer')
      return [Math.round(rect.height), Math.round(foot.getBoundingClientRect().top-foot.previousElementSibling.getBoundingClientRect().bottom)]
    })
  })
  console.log('Page height and footer clearance (pixels)',sizes)
  for(let i=0;i<sizes.length;i++){
    await page.locator('section').nth(i).screenshot({path:fileURLToPath(new URL((i+1)+'.png',preview))})
  }
  if (sizes.length!==6 || sizes.some(([h,gap])=>h>1122 || gap<7)) throw Error('Page overflows the A4 print area')
  await page.pdf({path:fileURLToPath(new URL('ScanStar.pdf',output)),printBackground:true,
    preferCSSPageSize:true,tagged:true})
} finally {
  await browser.close()
}
