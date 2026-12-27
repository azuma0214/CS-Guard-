const assert=require('node:assert/strict');
(async()=>{const b=await require('playwright').chromium.launch({channel:'chrome'});try{
const p=await b.newPage({viewport:{width:1440,height:940}});p.setDefaultTimeout(3500);
const click=x=>p.getByText(x,{exact:true}).first().click();
await p.goto(require('url').pathToFileURL(require('path').resolve('CS-Guard-Offline.html')).href);
await p.locator('.batch table .link').first().click();await p.locator('.show-source').click();
assert(!/核對重點|SHIP-3.2|判定理由|建議回覆/.test(await p.locator('article').first().innerText()));
await click('切換至原始 4 案例');await click('編輯');await click('完整 JSON');
let code=p.getByLabel('考題 JSON'),obj=JSON.parse(await code.inputValue());
obj.steps.push(structuredClone(obj.steps[0]));obj.steps[1].expected.must_mention=['  A  ','B'];obj.steps[1].expected.extension={nested:[1,false]};obj.extra='keep';
await code.fill(JSON.stringify(obj));await click('儲存');await click('編輯');
assert.equal(await p.locator('article details[open]').count(),0);
await p.getByLabel('標題',{exact:true}).fill('改標題');await click('儲存');await click('編輯');await click('完整 JSON');
assert.deepEqual(JSON.parse(await code.inputValue()),{...obj,title:'改標題'});console.log('2-step preservation PASS')
}finally{await b.close()}})()
