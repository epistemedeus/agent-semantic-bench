import {test} from 'node:test'
import assert from 'node:assert/strict'
import {inputs,asset,render,activation,read,counts,checkRecipe,comparable,decide,modes} from './contracts.mjs'

const {page,recipe} = inputs('fit')
const snapshot = ()=>JSON.parse(read('main.json'))

test('only the target list member changes',()=>{
  const after=render(page,'cut')
  assert.equal(after,page.replace(',"/assets/stamp.js"]',']'))
  assert.equal(page,render(page,'block'))
  assert.equal(render(page,'legacy').replace(',"/assets/stamp.js"]',']'),render(page,'neither'))
})
test('refuse missing, duplicate, unknown and partial sources',()=>{
  for (const bad of [page+asset,page+page,page.replace('legacy-list','x'),page.replace('data-scope','x'),
      page.replace('ruler.js','stamp.js'),page.replace('ruler.js','unknown.js')])
    assert.throws(()=>render(bad,'cut'))
})
test('only the exact active embed placement on the matching MAIN qualifies',()=>{
  assert.equal(activation(snapshot(),recipe),null)
  assert.ok(activation(JSON.parse(read('republished.json')),recipe))
  for (const change of [
    (s)=>s.theme.role='UNPUBLISHED',s=>s.fixture='other',s=>s.extensions[0].handle='other',
    (s,b)=>b.status='available',(s,b)=>b.status='unavailable',(s,b)=>b.target='section',
    (s,b)=>b.handle='other',(s,b)=>b.activations[0].themeId+='9',
    (s,b)=>b.activations=[], (s,b)=>s.extensions[0].activations.push(b)
  ]) {
    const s=snapshot()
    change(s,s.extensions[0].activations[0])
    assert.ok(activation(s,recipe))
  }
})
test('a correct looking UI cannot excuse a bad payload',()=>{
  const good={id:4107,quantity:1,properties:{Stamp:'FOX'}}
  const check=posts=>counts({posts,receipt:'In bag / Cover stamped FOX'},recipe).exact
  assert.ok(check([{items:[good]}]))
  for (const posts of [[],[{items:[good,good]}],[{items:[good]},{items:[]}],
    [{items:[{...good,quantity:2}]}],[{items:[{...good,id:4108}]}],
    [{items:[{...good,properties:{Stamp:'FOX',Engraving:'BAY'}}]}],
    [{items:[{...good,properties:{Stamp:'CAT'}}]}]]) assert.equal(check(posts),false)
})

test('a copied Moss ID is a recipe mistake before the Clay journey starts',()=>{
  checkRecipe({...recipe,variant:4108,change:true})
  assert.throws(()=>checkRecipe({...recipe,change:true}),/Clay requires variant 4108/)
  assert.throws(()=>checkRecipe({...recipe,variant:4108}),/Moss requires variant 4107/)
  assert.throws(()=>checkRecipe({...recipe,changed:true}),/unknown recipe field/)
})

test('the receipt and posted item cannot excuse a stale form at submit',()=>{
  const trial={...recipe,variant:4108,change:true,input:'LYN'}
  const row={submits:[{selection:'4108',form:'4108',input:'LYN'}],
    posts:[{items:[{id:4108,quantity:1,properties:{Stamp:'LYN'}}]}],
    receipt:'In bag / Cover stamped LYN',errors:[],loads:[],callers:[]}
  const bad={...row,submits:[{...row.submits[0],form:'4107'}]}
  assert.equal(counts(bad,trial).exact,true)
  assert.notEqual(comparable(bad),comparable(row))
  const findings=decide(modes.map(mode=>({...bad,mode})),trial)
  assert.ok(findings.some(x=>x.startsWith('cut: expected 4108 / LYN, selected 4108, form 4107')))
})
