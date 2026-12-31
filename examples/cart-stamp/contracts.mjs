import {createHash} from 'node:crypto'
import assert from 'node:assert/strict'
import {isDeepStrictEqual} from 'node:util'
import {readFileSync} from 'node:fs'

export const sha = data => createHash('sha256').update(data).digest('hex')
export const read = file => readFileSync(new URL(file,import.meta.url),'utf8')
export const names = ['fit','stale','twice','overlap','native','swap','stable']
export const modes = ['both','cut','legacy','neither','block']
export const asset = '/assets/stamp.js'
export const ruler = '/assets/ruler.js'
export const product = 'https://reed.invalid/en/products/field'
export const endpoint = '/en/cart/add.js'

// The two actions in this fixture have fixed destinations. A copied ID is
// a recipe error, even when a broken theme would post exactly that ID.
export class RecipeError extends Error {}
export function checkRecipe(recipe) {
  const keys=['fixture','theme','scope','field','input','change','variant']
  for (const k of Object.keys(recipe)) assert.ok(keys.includes(k),'unknown recipe field '+k)
  assert.ok(recipe.fixture && recipe.theme,'supply fixture and theme')
  assert.match(recipe.scope,/^[#.][a-z]+$/,'scope must be a simple ID or class')
  assert.ok(['mark','properties[Stamp]'].includes(recipe.field),'check field')
  assert.match(recipe.input,/^[A-Z]{3}$/,'input must be three uppercase letters A to Z')
  assert.ok(recipe.change===undefined || recipe.change===true,'omit change or set it to true')
  const target = recipe.change ? 4108 : 4107
  assert.equal(recipe.variant,target,(recipe.change?'Clay':'Moss')+' requires variant '+target+', got '+recipe.variant)
}

export function inputs(name) {
  let recipe
  try {
    assert.match(name,/^[a-z][a-z0-9_]*$/,'use a case name without a path or extension')
    recipe = JSON.parse(read('cases/'+name+'.json'))
    checkRecipe(recipe)
  } catch (error) {
    throw new RecipeError('INPUT '+name+' / '+(error.code==='ENOENT'?'missing case file':error.message))
  }
  const page = read('desk.html').replace('{{scope}}',recipe.scope).replace('{{field}}',recipe.field)
  const script = read('stamp.js'), neighbor = read('ruler.js')
  const source = sha(JSON.stringify([product,recipe,page,script,neighbor,
    ...['contracts.mjs','probe.mjs','trace.mjs','replay.mjs','package-lock.json'].map(read)]))
  return {recipe,page,script,neighbor,source}
}

// All independent variables are changed in the rendered document, before parsing.
// Fail if the fixture contract changed. Never infer the producer from a request.
export function render(page, mode) {
  assert.ok(modes.includes(mode))
  const lists = [...page.matchAll(/<script type="application\/json" id="legacy-list">([^<]+)<\/script>/g)]
  assert.equal(lists.length,1,'ambiguous legacy list')
  const [node,raw] = lists[0]
  const urls = JSON.parse(raw)
  assert.deepEqual(urls,[ruler,asset],'unknown or repeated legacy entry')
  const embeds = page.match(/<script async data-scope="[^"]+" src="\/assets\/stamp.js"><\/script>/g) || []
  assert.equal(embeds.length,1,'ambiguous embed')
  assert.equal(page.split(asset).length,3,'unaccounted asset reference')
  let html = page
  if (mode === 'cut' || mode === 'neither') {
    html = html.replace(node,node.replace(raw,JSON.stringify(urls.filter(x=>x!==asset))))
  }
  if (mode === 'legacy' || mode === 'neither') html = html.replace(embeds[0],'')
  return html
}

export function activation(snapshot, recipe) {
  const {fixture,theme,extensions} = snapshot
  if (fixture !== recipe.fixture || theme?.role !== 'MAIN' || !theme.updatedAt ||
      !/^gid:\/\/shopify\/OnlineStoreTheme\/[1-9]\d*$/.test(theme.id) ||
      theme.id !== recipe.theme) return 'MAIN identity mismatch'
  const ext = extensions?.filter(x=>x.type==='theme_app_extension' && x.handle==='bindery-tools')
  if (ext?.length!==1) return 'extension missing or ambiguous'
  const blocks = ext[0].activations?.filter(x=>x.handle==='stamp')
  if (blocks?.length!==1 || blocks[0].target!=='head' || blocks[0].status!=='active')
    return 'exact embed not active'
  const placements = blocks[0].activations
  if (placements?.length!==1 || placements[0].target!=='theme' ||
      placements[0].themeId!==theme.id) return 'embed placement mismatch'
  return null
}

export function counts(row,recipe) {
  const items = row.posts.flatMap(p=>Array.isArray(p?.items)?p.items:[])
  const target = {id:recipe.variant,quantity:1,properties:{Stamp:recipe.input}}
  const stamped = items.filter(i=>isDeepStrictEqual(i,target)).length
  const units = items.reduce((sum,i)=>sum+(Number.isSafeInteger(i?.quantity)?i.quantity:0),0)
  const matches = line=>isDeepStrictEqual(row.posts,[{items:[line]}])
  return {requests:row.posts.length,units,stamped,
    exact:matches(target) && row.receipt==='In bag / Cover stamped '+recipe.input,
    plain:matches({...target,properties:{}}) && row.receipt==='In bag / No cover stamp'}
}

export function decide(rows,recipe) {
  const reasons = []
  if (rows.length!==modes.length || !modes.every((m,i)=>rows[i]?.mode===m))
    return ['missing or reordered arms']
  for (const row of rows) {
    const {mode} = row
    const expected = {both:2,cut:1,legacy:1,neither:0,block:0}[mode]
    const tags = {both:[1,1],cut:[0,1],legacy:[1,0],neither:[0,0],block:[1,1]}[mode]
    if (row.sections!==(recipe.change?1:0)) reasons.push(mode+' section request mismatch')
    if (row.errors.length || row.pending!==0 || row.neighbor!==true || row.clicks!==1 ||
        row.prePosts!==0 || row.responses!==row.posts.length || row.executions!==expected ||
        row.legacyTags!==tags[0] || row.embedTags!==tags[1] ||
        (mode==='block' ? !row.blocked : row.blocked))
      reasons.push(mode+' invalid observation')
    const via = {both:'embed',cut:'embed',legacy:'legacy',neither:'theme'}[mode]
    if (row.callers.length!==row.posts.length || row.callers.some(x=>x.via==='unknown' || (via && x.via!==via)) ||
        row.loads.filter(x=>x.via==='legacy').length!==(mode==='block'?0:tags[0]) ||
        row.loads.filter(x=>x.via==='embed' && x.scope===recipe.scope).length!==(mode==='block'?0:tags[1]))
      reasons.push(mode+': caller or loader mismatch (saw '+row.callers.map(x=>x.via).join('+')+')')
    if (row.loads.length!==expected || new Set(row.loads.map(x=>x.id)).size!==expected)
      reasons.push(mode+' ambiguous execution IDs')
    if (row.callers.some(x=>x.via!=='theme' && !row.loads.some(l=>l.id===x.id && l.via===x.via)))
      reasons.push(mode+' caller has no matching execution')
    const s = row.submits?.[0]
    const id = String(recipe.variant)
    if (row.submits?.length!==1 || s?.selection!==id || s.form!==id || s.input!==recipe.input)
      reasons.push(mode+': expected '+id+' / '+recipe.input+', selected '+s?.selection+
        ', form '+s?.form+', entered '+s?.input)
    const c = counts(row,recipe)
    if (mode==='both' || mode==='cut') {
      if (!row.repeat || comparable(row)!==comparable(row.repeat)) reasons.push(mode+' plain replay mismatch')
    }
    if (['both','cut','legacy'].includes(mode) && !c.exact)
      reasons.push(mode+': expected one '+recipe.variant+' with only Stamp='+recipe.input+
        ', saw '+JSON.stringify(row.posts)+' / '+row.receipt)
    if (mode==='neither' && !c.plain) reasons.push('neither: independent producer or invalid negative control')
    // The URL block is a diagnostic. Its stamp count never determines success.
  }
  return reasons
}

export function comparable(row) {
  const {html,screen,posts,responses,clicks,receipt,neighbor,errors,pending,prePosts} = row
  return sha(JSON.stringify({html,screen,posts,responses,clicks,receipt,neighbor,errors,pending,prePosts,sections:row.sections,submits:row.submits}))
}

export function validity(receipt, snapshot, current) {
  if (receipt.source!==current.source) return 'source or recipe changed'
  if (receipt.state!==sha(JSON.stringify(snapshot))) return 'publication or activation changed'
  if (receipt.rows.some(r=>r.html!==sha(render(current.page,r.mode)))) return 'document changed'
  if (receipt.verdict==='HOLD') return receipt.reasons[0] || 'prior hold'
  return activation(snapshot,current.recipe) || decide(receipt.rows,current.recipe)[0] || receipt.reasons?.[0] || null
}
