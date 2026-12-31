import {mkdirSync,mkdtempSync,writeFileSync} from 'node:fs'
import {createRequire} from 'node:module'
import {execFileSync} from 'node:child_process'
import {fileURLToPath} from 'node:url'
import {RecipeError,inputs,read,activation,names,modes,asset,product,endpoint,sha,render,
  validity,decide} from './contracts.mjs'
import {launch,probe,observationMs} from './probe.mjs'
import {board} from './board.mjs'

const requested = process.argv[2]
if (process.argv.length>3) throw Error('Use node replay.mjs [case_name]')
const chosen = requested ? [requested] : names
const snapshot = ()=>JSON.parse(read('main.json'))
const start = snapshot()
const state = sha(JSON.stringify(start))
const fixtures = new Map()
for (const name of chosen) {
  try { fixtures.set(name,inputs(name)) }
  catch (error) {
    if (!(error instanceof RecipeError)) throw error
    console.error(error.message)
    process.exit(3)
  }
}
for (const {recipe} of fixtures.values()) {
  const issue = activation(start,recipe)
  if (issue) { console.error('HOLD',issue); process.exit(2) }
}
const root = mkdtempSync('replay-')
console.log('Fictional only. Output',root)
const write = (file,data)=>writeFileSync(root+'/'+file,data)
const begin = Date.now()
const browser = await launch()
const result = {
  kind:'Fictional fixture observations only',started:new Date(begin).toISOString(),
  browser:browser.version(),node:process.version,platform:process.platform,arch:process.arch,
  playwrightCore:createRequire(import.meta.url)('playwright-core/package.json').version,
  product,endpoint,asset,assetSha256:sha(read('stamp.js')),observationMs,
  snapshot:start,contexts:0,runs:[]
}
try {
  for (const [name,input] of fixtures) {
    const dir = root+'/'+name
    mkdirSync(dir)
    mkdirSync(dir+'/plain')
    const run = {name,recipe:input.recipe,source:input.source,state,rows:[]}
    for (const mode of modes) {
      write(name+'/'+mode+'.html',render(input.page,mode))
      const row = await probe(browser,input,mode,dir)
      result.contexts++
      run.rows.push(row)
    }
    // Reverse order and turn off JS coverage and the DevTools logpoint.
    for (const mode of ['cut','both']) {
      const repeat = await probe(browser,input,mode,dir+'/plain',true)
      result.contexts++
      run.rows.find(r=>r.mode===mode).repeat = repeat
      write(name+'/plain/'+mode+'.json',JSON.stringify(repeat,null,2))
    }
    run.reasons = decide(run.rows,input.recipe)
    const issue = validity(run,snapshot(),inputs(name))
    if (issue && !run.reasons.includes(issue)) run.reasons.unshift(issue)
    result.runs.push(run)
  }
} finally { await browser.close() }

for (const run of result.runs) {
  const issue = validity(run,snapshot(),inputs(run.name))
  if (issue && !run.reasons.includes(issue)) run.reasons.unshift(issue)
  run.verdict = run.reasons.length ? 'HOLD' : 'EXACT'
  const summary = run.rows.map(r=>r.mode+'='+r.counts.stamped+'/'+r.posts.length+
    '('+r.callers.map(c=>c.via).join('+')+')').join(' ')
  console.log(run.name,run.verdict,summary)
  if (run.reasons.length) console.log(' ',run.reasons.join(' | '))
  write(run.name+'/receipt.json',JSON.stringify(run,null,2))
}
result.elapsedMs = Date.now()-begin
write('evidence.json',JSON.stringify(result,null,0)+'\n')
board(result,root)
console.log('Matched lines / POSTs (caller). Open '+root+'/proof.html')
if (requested && result.runs[0].reasons.length) process.exitCode=2
// A completed collection can still contain a regression. Check the original
// seven cases with the separate reader, after saving the evidence on disk.
if (!requested) {
  try {
    execFileSync(process.execPath,[fileURLToPath(new URL('audit.mjs',import.meta.url)),
      root+'/evidence.json'],{stdio:'inherit'})
  } catch {
    console.error('Suite regression or failed audit. Inspect '+root+'/proof.html')
    process.exitCode=1
  }
}
