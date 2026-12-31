#!/usr/bin/env node
import { readFileSync } from 'node:fs';
import { check } from './check.mjs';
import { scenario } from './examples.mjs';

const examples = ['reference','unlisted','unavailable','ambiguous','contradiction','uncited','trimmed','jacket'];
const help = `Usage
  ask-return-check demo
  ask-return-check example NAME > case.json
  ask-return-check check case.json    (or - for stdin)
Examples
  ${examples.join(', ')}
Exit codes for check
  0 matches, 1 hold, 2 input or usage error
Use only local synthetic data. No network requests.`;
const [cmd, arg, ...extra] = process.argv.slice(2);
const print = value => console.log(JSON.stringify(value, null, 2));
function demo() {
  console.log('Shopify Ask | Offline replay');
  const sample = scenario('jacket');
  const modern = sample.call.reply.result.structuredContent;
  const legacyView = data => typeof data.answer === 'string' ? data.answer : '(no string answer)';
  const old = { answer:'Unworn sale jackets with tags attached can be returned within 14 days of delivery.' };
  console.log('Old string parser on a legacy mock: ' + legacyView(old));
  console.log('Old string parser on Ask: ' + legacyView(modern));
  console.log('\ncase            discovery  rpc        response   condition  source     render     result');
  for (const key of examples) {
    const c = scenario(key);
    const r = check(c);
    console.log(key.padEnd(16) + Object.values(r.stages).map(s => s.padEnd(11)).join('') +
      (r.ok ? 'match' : r.reason));
    if (key === 'jacket') console.log('\n' + c.expected.ask.query + '\n' + r.buyer.answer + '\n' + r.buyer.source);
    if (r.ok !== ['reference','jacket'].includes(key)) process.exitCode = 1;
  }
}
if (extra.length || (arg !== undefined && !['example','check'].includes(cmd))) {
  console.error(help);
  process.exitCode = 2;
} else if (!cmd || cmd === 'demo') demo();
else if (cmd === '--help' || cmd === '-h') console.log(help);
else if (cmd === 'example' && examples.includes(arg)) print(scenario(arg));
else if (cmd === 'check' && arg) {
  try {
    const c = JSON.parse(readFileSync(arg === '-' ? 0 : arg, 'utf8'));
    const result = check(c);
    print(result);
    process.exitCode = result.ok ? 0 : 1;
  } catch {
    console.error('Could not check the input. Supply one local UTF-8 JSON file.');
    process.exitCode = 2;
  }
} else {
  console.error(help);
  process.exitCode = 2;
}
