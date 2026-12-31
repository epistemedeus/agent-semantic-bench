import {readFileSync,writeFileSync} from 'node:fs'
import {read,sha} from './contracts.mjs'

// Retain only distinct real screenshots. No screenshot is painted by this report.
export function board(result,root) {
  const data = result.runs.map(run=>({
    name:run.name,verdict:run.verdict,reasons:run.reasons,recipe:run.recipe,
    rows:run.rows.map(r=>{
      const bytes=readFileSync(root+'/'+run.name+'/'+r.mode+'.png')
      if (sha(bytes)!==r.screen) throw Error('Screenshot changed')
      const file='view-'+r.screen.slice(0,16)+'.png'
      writeFileSync(root+'/'+file,bytes)
      return {...r,file}
    })
  }))
  const json = JSON.stringify({data,asset:result.assetSha256,version:result.browser})
  writeFileSync(root+'/proof.html',read('report.html').replace('/*DATA*/',()=>json.replaceAll('<','\\u003c')))
}
