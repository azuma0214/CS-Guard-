const assert=require('node:assert/strict'),http=require('node:http'),{once}=require('node:events'),{spawn}=require('node:child_process');
(async()=>{
const received=[];
const mock=http.createServer(async(req,res)=>{
 let body='';for await(const c of req)body+=c;
 if(req.method==='POST'){received.push([req.url,JSON.parse(body)]);res.writeHead(202).end('{"run_id":"test"}');return}
 res.end(JSON.stringify(req.url.startsWith('/scenarios')?require('./fixtures/scenarios.json'):{status:'running'}))
});
mock.listen(18000,'127.0.0.1');await once(mock,'listening');
const child=spawn(process.execPath,['server.mjs'],{env:{...process.env,MODE:'live',ROLE:'editor',CSGUARD_API_KEY:'test'}});
let browser;
try{
 const password=String((await once(child.stdout,'data'))[0]).trim().split(' ').pop();
 browser=await require('playwright').chromium.launch({channel:'chrome'});
 for(const [width,flags] of [[1440,['D1']],[375,['D1','D16']],[375,[]]]){
 const p=await browser.newPage({httpCredentials:{username:'D',password},viewport:{width,height:850}});p.setDefaultTimeout(4500);
 await p.goto('http://127.0.0.1:3210/');
 await p.getByRole('checkbox').first().check();await p.getByRole('button',{name:/設定測試/}).click();
 await p.getByText('選擇缺陷 D1～D16').click();
 const boxes=p.locator('fieldset input[type=checkbox]');assert.equal(await boxes.count(),16);
 for(const flag of flags)await boxes.nth(Number(flag.slice(1))-1).check();
 if(!flags.length){await boxes.first().check();await p.getByText('清除缺陷').click()}
 assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
 const send=p.waitForResponse(r=>r.url().includes('/runs?background=true'));
 await p.getByRole('button',{name:/送出測試/}).click();assert.equal((await send).status(),202);
 assert.deepEqual(received.at(-1),['/runs?background=true',{scenario_ids:['SC-001'],buffer_window_ms:4000,defects:flags}]);
 console.log(width,flags,'PASS');await p.close();
 }
}finally{child.kill();mock.close();await browser?.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
