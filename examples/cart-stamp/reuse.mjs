import {readFileSync} from 'node:fs'
import {validity,inputs} from './contracts.mjs'

const load = file=>JSON.parse(readFileSync(file,'utf8'))
const run = load(process.argv[2])
const current = load(process.argv[3] || 'main.json')
const issue = validity(run,current,inputs(run.name))
console.log(issue?'HOLD: '+issue:'EXACT for unchanged fixture inputs only')
if (issue) process.exitCode=2
