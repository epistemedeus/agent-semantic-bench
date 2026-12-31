import {trace} from './trace.mjs'
import {chromium} from 'playwright-core'
import {existsSync} from 'node:fs'
import {asset,ruler,endpoint,product,render,sha,counts} from './contracts.mjs'

export const observationMs = 500
export async function launch() {
  const executablePath = ['/usr/local/bin/google-chrome','/usr/bin/google-chrome',
    '/usr/bin/chromium','/Applications/Google Chrome.app/Contents/MacOS/Google Chrome']
    .find(x=>existsSync(x))
  return chromium.launch({executablePath,headless:true,
    args:['--disable-background-networking','--host-resolver-rules=MAP * ~NOTFOUND']})
}

export async function probe(browser,input,mode,directory,plain=false) {
  const {recipe,script,neighbor,page:base} = input
  const html = render(base,mode)
  const origin = new URL(product).origin
  const ctx = await browser.newContext({offline:true,serviceWorkers:'block',
    viewport:{width:480,height:320},deviceScaleFactor:1,locale:'en-US'})
  const row = {mode,html:sha(html),sections:0,posts:[],responses:0,blocked:0,gets:0,errors:[]}
  try {
    await ctx.route('**/*',async route=>{
      const req = route.request(), url = req.url()
      if (req.method()==='GET') {
        if (url===product) return route.fulfill({contentType:'text/html',body:html})
        if (url===product+'?variant=4108&section_id=sheet') {
          row.sections++
          const section = base.match(/<section [^>]+>[\s\S]*?<\/section>/)[0]
            .replace('name="id" value="4107"','name="id" value="4108"').replace('Moss linen','Clay linen')
            .replace('<article>', '<article style="background:#964e36;border-color:#793e30">')
          return route.fulfill({contentType:'text/html',body:section})
        }
        if (url===origin+ruler) return route.fulfill({contentType:'text/javascript',body:neighbor})
        if (url===origin+asset) {
          row.gets++
          if (mode==='block') { row.blocked++; return route.abort() }
          return route.fulfill({contentType:'text/javascript',body:script})
        }
      }
      if (url===origin+endpoint && req.method()==='POST') {
        let body
        try { body=JSON.parse(req.postData()) } catch { row.errors.push('bad POST') }
        row.posts.push(body)
        // Echo only what the browser sent. No expected values or case logic.
        return route.fulfill({json:{items:body?.items??[]}})
      }
      row.errors.push('unexpected request')
      return route.abort()
    })
    const p = await ctx.newPage()
    p.setDefaultTimeout(4000)
    p.on('pageerror',()=>row.errors.push('page error'))
    const active = new Set()
    p.on('request',r=>active.add(r))
    p.on('requestfinished',r=>{
      active.delete(r)
      if (r.url()===origin+endpoint && r.method()==='POST') row.responses++
    })
    p.on('requestfailed',r=>{
      active.delete(r)
      if (!(mode==='block' && r.url()===origin+asset)) row.errors.push('request failed')
    })
    let clicks=0
    await p.exposeFunction('countGesture',()=>{clicks++})
    row.submits=[]
    await p.exposeFunction('recordSubmit',data=>row.submits.push(data))
    await p.addInitScript(()=>{
      document.addEventListener('submit',e=>{
        const finish = document.querySelector('select[aria-label="Finish"]')
        window.recordSubmit({
          selection:finish?.value,
          form:e.target.elements.namedItem('id')?.value,
          input:e.target.querySelector('#mark')?.value
        })
      },true)
      document.addEventListener('click',e=>{
        if (e.isTrusted && e.target.closest('button[type=submit]')) window.countGesture()
      },true)
    })
    const finish = plain ? null : await trace(ctx,p,row)
    await p.goto(product)
    await p.getByText('3 left',{exact:true}).waitFor()
    // The unrelated tag is the first async insertion. Its DOM effect
    // establishes that the legacy loop ran. Also drain pending script loads.
    for (let i=0; i<100 && active.size; i++) await p.waitForTimeout(20)
    if (active.size) row.errors.push('loading never settled')
    if (recipe.change) {
      await p.getByRole('combobox',{name:'Finish'}).selectOption({label:'Clay linen'})
      await p.locator('#sheet').getByText(/Clay linen/).waitFor()
    }
    await p.getByRole('textbox',{name:/Cover stamp/}).fill(recipe.input)
    row.neighbor = await p.getByText('0 left',{exact:true}).isVisible()
    row.prePosts = row.posts.length
    await p.getByRole('button',{name:'Add to bag',exact:true}).click()
    await p.waitForTimeout(observationMs)
    if (!(await p.locator('output').isVisible())) row.errors.push('hidden receipt')
    row.receipt = (await p.locator('output').innerText()).replace(/\s+/g,' ').trim()
    row.clicks = clicks
    ;[row.legacyTags,row.embedTags] = await p.evaluate(path=>{
      const tags = [...document.scripts].filter(s=>s.src===location.origin+path)
      const embeds = tags.filter(s=>s.hasAttribute('data-scope')).length
      return [tags.length-embeds,embeds]
    },asset)
    if (finish) await finish(script)
    const png = await p.screenshot({path:directory+'/'+mode+'.png',animations:'disabled'})
    row.screen = sha(png)
    row.pending = active.size
    row.counts = counts(row,recipe)
    return row
  } finally { await ctx.close() }
}
