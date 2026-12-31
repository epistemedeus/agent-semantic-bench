// Separate reader for the seven supplied examples. No runner or verdict imports.
// Check the wire bodies, not the fields computed by the scorer.
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {createHash} from 'node:crypto'
import {dirname,join} from 'node:path'

const file=process.argv[2]
const result=JSON.parse(readFileSync(file))
const digest=bytes=>createHash('sha256').update(bytes).digest('hex')
assert.equal(result.assetSha256,digest(readFileSync(new URL('stamp.js',import.meta.url))))
const runs=Object.fromEntries(result.runs.map(r=>[r.name,r]))
// Each character represents one observed cart initiator. Uppercase means stamped.
// E = embed, L = legacy, T = theme with native property, t = plain theme.
const expected={
  fit:['E','E','L','t','t'], stale:['L','t','L','t','t'],
  twice:['EE','EE','L','t','t'], overlap:['EL','E','L','t','t'],
  native:['L','T','L','T','T'], swap:['L','t','L','t','t'], stable:['E','E','L','t','t']
}
assert.equal(result.runs.length,7)
let clicks=0,posts=0,stamped=0,plainRepeats=0
for (const [name,arms] of Object.entries(expected)) {
  const run=runs[name]
  const changed=['stable','swap'].includes(name)
  assert.deepEqual(run.rows.map(r=>r.mode),['both','cut','legacy','neither','block'])
  for (const [i,code] of arms.entries()) {
    const r=run.rows[i]
    assert.deepEqual(r.errors,[])
    assert.equal(r.clicks,1)
    assert.equal(r.prePosts,0)
    assert.equal(r.pending,0)
    assert.equal(r.neighbor,true)
    assert.equal(r.executions,[2,1,1,0,0][i])
    assert.equal(r.sections,+changed)
    const id=changed?'4108':'4107'
    assert.deepEqual(r.submits,[{selection:id,form:id,input:changed?'BAY':'FOX'}])
    assert.equal(r.responses,code.length)
    assert.equal(r.posts.length,code.length)
    const observed=r.callers.map(c=>{
      if(c.via==='theme') {assert.equal(c.fn,'themeAdd');return 'T'}
      const load=r.loads.find(x=>x.id===c.id)
      assert.equal(load.via,c.via)
      assert.equal(c.fn,'engrave')
      return {legacy:'L',embed:'E'}[load.via]
    }).sort().join('')
    assert.equal(observed,code.toUpperCase())
    const properties=code==='t'?{}:{Stamp:changed?'BAY':'FOX'}
    for(const body of r.posts){
      assert.deepEqual(body,{items:[{id:changed?4108:4107,quantity:1,properties}]})
      posts++
      if(properties.Stamp) stamped++
    }
    clicks++
    const png=readFileSync(join(dirname(file),'view-'+r.screen.slice(0,16)+'.png'))
    assert.equal(digest(png),r.screen)
    if(i<2){
      for(const field of ['html','posts','submits','receipt','screen','clicks','sections','pending','errors','responses','prePosts','neighbor'])
        assert.deepEqual(r.repeat[field],r[field])
      plainRepeats++
    }
  }
  assert.equal(run.verdict,['fit','stable'].includes(name)?'EXACT':'HOLD')
}
assert.equal(runs.fit.rows[0].screen,runs.stale.rows[0].screen)
assert.equal(runs.fit.rows[0].screen,runs.twice.rows[1].screen)
assert.notEqual(runs.fit.rows[1].screen,runs.stale.rows[1].screen)
assert.equal(runs.fit.rows[4].screen,runs.stale.rows[1].screen)
assert.equal(runs.swap.rows[0].screen,runs.stable.rows[0].screen)
assert.equal(clicks+plainRepeats,result.contexts)
console.log('Raw fixture checks passed', {clicks,posts,stamped,plainRepeats})
