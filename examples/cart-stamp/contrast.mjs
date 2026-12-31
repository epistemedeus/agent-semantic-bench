// One image for issue trackers. Its four panels use the captured browser PNGs.
import {readFileSync,writeFileSync} from 'node:fs'
import {resolve} from 'node:path'
import {launch} from './probe.mjs'
import {sha} from './contracts.mjs'
import assert from 'node:assert/strict'

const root=resolve(process.argv[2])
const result=JSON.parse(readFileSync(root+'/evidence.json'))
const [fit,stale]=['fit','stale'].map(n=>result.runs.find(r=>r.name===n))
assert.equal(fit.rows[0].screen,stale.rows[0].screen)
assert.equal(fit.verdict,'EXACT')
assert.equal(stale.rows[1].counts.plain,true)
function panel(row) {
  const png=readFileSync(root+'/view-'+row.screen.slice(0,16)+'.png')
  assert.equal(sha(png),row.screen)
  return '<article><img src="data:image/png;base64,'+png.toString('base64')+'"><div class="'+
    (row.counts.exact?'yes':'no')+'">'+row.callers[0].via+' &nbsp; / &nbsp; '+row.posts.length+
    ' POST &nbsp; / &nbsp; stamped lines &nbsp; '+row.counts.stamped+'</div></article>'
}
const b=await launch()
try {
  const p=await b.newPage({offline:true,serviceWorkers:'block',viewport:{width:880,height:100}})
  await p.route('**/*',r=>r.abort())
  await p.setContent(`<!doctype html><style>
    *{box-sizing:border-box}body{margin:0;background:#fff;color:#183739;padding:25px 28px 22px;font:16px Arial}
    small{letter-spacing:1.5px;font:bold 12px Arial}
    h1{margin:8px 0 5px;font:32px Georgia,serif}p{margin:0 0 18px;color:#365558}
    main{display:grid;grid-template-columns:1fr 1fr;gap:10px 18px}
    img{width:100%;display:block}article{border:1px solid #c9d2ce;border-radius:6px;overflow:hidden}
    div{font:bold 15px Arial;padding:9px 12px}.yes{background:#d5eee5;color:#0c5140}.no{background:#fce3d7;color:#862d12}
    aside{grid-column:span 2;font:13px Arial;color:#476160;letter-spacing:1.3px;margin-top:5px}
    footer{font:14px Arial;margin-top:15px;color:#365558}
  </style><small>FICTIONAL PRODUCT &nbsp; / &nbsp; CHROME REPLAY &nbsp; / &nbsp; ONE CLICK PER PANEL</small>
  <h1>Same screen, same script. Only one stamp survives.</h1>
  <p>Both embeds ran. The second targeted a section that no longer existed.</p>
  <main><b>Fit &nbsp; / &nbsp; #counter</b><b>Stale selector &nbsp; / &nbsp; #retired</b>
  <aside>01 &nbsp; BOTH LOADERS &nbsp; / &nbsp; IDENTICAL SCREENSHOTS</aside>
  ${panel(fit.rows[0])}${panel(stale.rows[0])}
  <aside>02 &nbsp; LEGACY LIST ENTRY REMOVED &nbsp; / &nbsp; SHARED ASSET STILL AVAILABLE</aside>
  ${panel(fit.rows[1])}${panel(stale.rows[1])}</main>
  <footer>The label below each screenshot identifies the cart caller. All requests stayed inside the fixture.</footer>`)
  await p.evaluate(()=>Promise.all(Array.from(document.images).map(i=>i.decode())))
  const cdp=await p.context().newCDPSession(p)
  const {cssContentSize}=await cdp.send('Page.getLayoutMetrics')
  const {data}=await cdp.send('Page.captureScreenshot',{format:'webp',quality:74,
    captureBeyondViewport:true,clip:{...cssContentSize,scale:1}})
  writeFileSync(root+'/contrast.webp',Buffer.from(data,'base64'))
} finally {await b.close()}
