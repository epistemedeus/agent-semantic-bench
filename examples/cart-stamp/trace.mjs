// Correlate identical asset executions with actual cart requests in Chromium.
// A non-pausing DevTools logpoint reads the classic script element at entry.
// Each initiator stack names the compiled script ID, scoped to this one page.
import {asset,product,endpoint} from './contracts.mjs'
export async function trace(ctx,p,row) {
  const cdp = await ctx.newCDPSession(p)
  const origin = new URL(product).origin
  const loads = row.loads = []
  const callers = row.callers = []
  await cdp.send('Network.enable')
  await cdp.send('Runtime.enable')
  await cdp.send('Debugger.enable')
  cdp.on('Runtime.consoleAPICalled',e=>{
    if (e.args[0]?.value!=='stamp-entry') return
    const frame = e.stackTrace?.callFrames.find(x=>x.url===origin+asset)
    const scope = e.args[1]?.value
    if (!frame || typeof scope!=='string') { row.errors.push('missing script identity'); return }
    loads.push({id:frame.scriptId,via:scope==='legacy'?'legacy':'embed',scope})
  })
  await cdp.send('Debugger.setBreakpointByUrl',{
    lineNumber:0,url:origin+asset,
    condition:"(console.debug('stamp-entry',document.currentScript ? (document.currentScript.dataset.scope ?? 'legacy') : null),false)"
  })
  cdp.on('Network.requestWillBeSent',e=>{
    if (e.request.url!==origin+endpoint || e.request.method!=='POST') return
    const stack = e.initiator.stack?.callFrames??[]
    const frame = stack.find(x=>x.url===origin+asset || (x.url===product && x.functionName==='themeAdd'))
    const id = frame?.scriptId
    const via = frame?.url===product ? 'theme' : loads.find(x=>x.id===id)?.via??'unknown'
    callers.push({id,via,fn:frame?.functionName,line:frame?.lineNumber+1})
  })
  await p.coverage.startJSCoverage()
  return async script=>{
    const coverage = await p.coverage.stopJSCoverage()
    const executed = coverage.filter(e=>e.url===origin+asset && e.functions[0]?.ranges[0]?.count>0)
    row.executions = executed.reduce((n,e)=>n+e.functions[0].ranges[0].count,0)
    if (executed.some(e=>e.source!==script)) row.errors.push('asset bytes differ')
    if (loads.length!==executed.length || executed.some(e=>loads.filter(l=>l.id===e.scriptId).length!==1))
      row.errors.push('coverage and script identities disagree')
  }
}
