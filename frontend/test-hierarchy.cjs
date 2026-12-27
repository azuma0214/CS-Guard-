const assert=require('node:assert/strict');
(async()=>{const b=await require('playwright').chromium.launch({channel:'chrome'});try{
const p=await b.newPage({viewport:{width:390,height:844}});p.setDefaultTimeout(4000);
await p.goto(require('url').pathToFileURL(require('path').resolve('CS-Guard-Offline.html')).href);
const search=p.getByLabel('搜尋考題');await search.fill('no match 995');assert.equal(await p.locator('.question-row').count(),0);await search.fill('');
let box=p.getByLabel('SC-001',{exact:true});await box.focus();await p.keyboard.press('Space');assert(await box.isChecked());await p.keyboard.press('Tab');assert(await p.locator('.disclosure').first().evaluate(n=>n.matches(':focus-visible')));await p.keyboard.press('Enter');await p.locator('article.scenario').waitFor();await p.keyboard.press('Enter');
await p.locator('.question-row').first().getByRole('button',{name:'編輯'}).click();await p.getByLabel('情境名稱',{exact:true}).fill('確認付款狀態及出貨日期'.repeat(8));await p.getByText('儲存',{exact:true}).click();assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth),390);
await p.getByText('設定測試（1）').click();await p.getByText('開始模擬測試').click();await p.locator('.legend button').nth(1).click();assert.equal(await p.locator('.batch > details').count(),1);await p.locator('.legend button').first().click();assert.equal(await p.locator('.batch > details').count(),0);assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth),390);console.log('Keyboard, long title, empty state and legend filters PASS')
}finally{await b.close()}})()
