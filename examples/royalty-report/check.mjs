import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';
import assert from 'node:assert/strict';
const html=readFileSync(new URL('./compare.html',import.meta.url),'utf8');
const fields={};
for(const [,tag,id] of html.matchAll(/<(\w+) id="(\w+)"/g)){
  fields[id]={tagName:tag.toUpperCase(),id,get value(){return this.raw},set value(v){this.raw=String(v)},raw:tag==='select'?'?':''};
}
fields.mode.value='dk';
const document={
  getElementById:id=>fields[id],
  querySelectorAll:()=>Object.values(fields).filter(f=>['INPUT','SELECT'].includes(f.tagName)&&f.id!=='mode'),
  addEventListener(type,fn){assert.equal(type,'input');this.refresh=fn}
};
for (const section of ['dk','sy','direct']) {
  const markup=html.split('<section id="'+section+'"')[1].split('</section>')[0];
  fields[section].querySelectorAll=()=>document.querySelectorAll().filter(f=>markup.includes('id="'+f.id+'"'));
}
runInNewContext(html.split('<script>')[1].split('</script>')[0],{document},{timeout:1000});
const expect=re=>assert.match(fields.result.textContent,re);
for (const [id,re] of [['mixed',/Below by 15.00/],['gap',/Apparent excess 30.00/],['limited',/Unknown/]]) {
  fields[id].onclick();
  expect(re);
}
fields.mode.value='sy';
document.refresh();
assert(fields.dk.hidden && !fields.sy.hidden);
fields.transfer.onclick();
expect(/Matches/);
fields.sent.value='0';
document.refresh();
expect(/Unresolved/);
fields.enrolled.value='no';
document.refresh();
expect(/Matches/);
fields.clear.onclick();
expect(/Need all three/);
fields.mode.value='direct';
document.refresh();
assert(fields.dk.hidden && fields.sy.hidden && !fields.direct.hidden);
fields.allocation.onclick();
expect(/remaining 30\.00\nLabel report after direct payment 80\.00/);
fields.paid.value='51';
document.refresh();
expect(/conflict/);
fields.paid.value='';
document.refresh();
expect(/Unknown/);
fields.paid.value='0.000000000001';
document.refresh();
expect(/49\.999999999999/);

fields.mode.value='dk';
fields.mixed.onclick();
assert.equal(fields.paid.value,'0.000000000001');
expect(/Below by 15\.00/);
fields.clear.onclick();
assert.equal(fields.paid.value,'');
expect(/Unknown/);
