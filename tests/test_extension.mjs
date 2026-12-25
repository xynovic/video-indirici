import {spawn} from 'node:child_process'; import fs from 'node:fs'; import path from 'node:path'; import os from 'node:os'; import {fileURLToPath} from 'node:url';
// Usage: node test_extension.mjs [python.exe]. Tries the extension in a separate, temporary Chrome.
const HERE=path.dirname(fileURLToPath(import.meta.url)), S=path.join(os.tmpdir(),'vi-ext-test'), EXT=path.join(HERE,'..','eklenti'), PY=process.argv[2]||'python', LOG=S+'/door.log'; fs.mkdirSync(S+'/shots',{recursive:true}); fs.rmSync(LOG,{force:true}); fs.rmSync(S+'/cx',{recursive:true,force:true});
let door=null; const startDoor=async()=>{door=spawn(PY,[HERE+'/door.py',LOG,'60'],{stdio:'ignore'}); for(let i=0;i<50&&!(fs.existsSync(LOG)&&fs.readFileSync(LOG,'utf8').includes('READY'));i++)await sleep(100);};
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
const c=spawn('C:/Program Files/Google/Chrome/Application/chrome.exe',['--headless=new','--remote-debugging-pipe','--enable-unsafe-extension-debugging','--user-data-dir='+S+'/cx','--no-first-run','--window-size=1280,900','--lang=tr','about:blank'],{stdio:['ignore','ignore','ignore','pipe','pipe']});
let id=0,buf=Buffer.alloc(0);const wait=new Map(),on=[];
c.stdio[4].on('data',d=>{buf=Buffer.concat([buf,d]);let i;while((i=buf.indexOf(0))>=0){const m=JSON.parse(buf.subarray(0,i).toString());buf=buf.subarray(i+1);if(m.id){const w=wait.get(m.id);wait.delete(m.id);m.error?w[1](new Error(JSON.stringify(m.error))):w[0](m.result);}else on.forEach(f=>f(m));}});
const cmd=(method,params={},sessionId)=>new Promise((a,b)=>{const n=++id;wait.set(n,[a,b]);c.stdio[3].write(JSON.stringify({id:n,method,params,sessionId})+'\0');});
let fails=0;const ok=(n,v,x='')=>{console.log((v?'ok   ':'FAIL ')+n+(x!==''?'  ['+x+']':''));if(!v)fails++;};
const attach=async t=>(await cmd('Target.attachToTarget',{targetId:t,flatten:true})).sessionId;
const ev=async(s,e)=>{const r=await cmd('Runtime.evaluate',{expression:e,awaitPromise:true,returnByValue:true,userGesture:true},s);if(r.exceptionDetails)throw new Error(JSON.stringify(r.exceptionDetails).slice(0,400));return r.result.value;};
const until=async(f,ms=8000)=>{const e=Date.now()+ms;let v;while(Date.now()<e){try{v=await f();if(v)return v;}catch{}await sleep(100);}return v;};
const targets=async()=>(await cmd('Target.getTargets')).targetInfos;
const YT='<!doctype html><title>yt</title><body style="margin:0"><div id="movie_player" style="position:relative;width:800px;height:450px;background:#222"><video></video></div><script>document.getElementById("movie_player").addEventListener("click",()=>window.played=1)</script>';
const X='<!doctype html><title>x</title><body><article><a href="/ali">ali</a><a href="/ali/status/111"><time>1sa</time></a><div data-testid="videoPlayer" style="width:500px;height:300px;background:#222"><div data-testid="videoComponent"><video></video></div></div></article><article><a href="/veli/status/222"><time>2sa</time></a><p>video yok</p></article>';
const page=async(url,html)=>{const {targetId}=await cmd('Target.createTarget',{url:'about:blank'});const s=await attach(targetId);
 if(html){await cmd('Fetch.enable',{patterns:[{urlPattern:'https://*'}]},s);on.push(m=>{if(m.method==='Fetch.requestPaused'&&m.sessionId===s)(m.params.resourceType==='Document'?cmd('Fetch.fulfillRequest',{requestId:m.params.requestId,responseCode:200,responseHeaders:[{name:'content-type',value:'text/html; charset=utf-8'}],body:Buffer.from(html).toString('base64')},s):cmd('Fetch.failRequest',{requestId:m.params.requestId,errorReason:'Failed'},s)).catch(()=>{});});}
 await cmd('Page.enable',{},s);await cmd('Page.navigate',{url},s);return{s,targetId};};
const shot=async(s,n)=>fs.writeFileSync(S+'/shots/'+n+'.png',Buffer.from((await cmd('Page.captureScreenshot',{},s)).data,'base64'));
const B='document.querySelector(".video-indirici-dugme")',T='document.getElementById("video-indirici-mesaj")?.textContent';
const got=()=>fs.existsSync(LOG)?fs.readFileSync(LOG,'utf8').split('\n').filter(l=>l.startsWith('http')):[];
try{
 const {id:ext}=await cmd('Extensions.loadUnpacked',{path:EXT}); ok('extension loads',!!ext,ext);
 const opt=await until(async()=>(await targets()).find(t=>t.url.includes(ext+'/options.html'))); ok('options page opens after install',!!opt); const o=await attach(opt.targetId);
 const y=await page('https://www.youtube.com/watch?v=jNQXAC9IVRw&t=5s',YT); ok('button on YouTube',await until(()=>ev(y.s,`!!${B}`)));
 const n0=(await targets()).filter(t=>t.url.includes('options.html')).length; await ev(y.s,B+'.click()'); ok('no code yet',(await until(()=>ev(y.s,T)))?.includes('kodunu'),await ev(y.s,T)); ok('player did not take the click',!(await ev(y.s,'window.played')));
 const save=async code=>{await ev(o,`document.getElementById('token').value=${JSON.stringify(code)};document.getElementById('result').textContent='';document.querySelector('form').requestSubmit()`);await sleep(150);return until(async()=>{const t=await ev(o,'document.getElementById("result").textContent');return t&&t!=='Deneniyor…'?t:'';});};
 let r=await save('dogru-kod'); ok('program closed: options say so',r.includes('kapalı'),r);
 await until(async()=>(await ev(y.s,B+'.textContent'))==='İndir'); await ev(y.s,B+'.click()'); ok('program closed: page says so',await until(async()=>(await ev(y.s,T))?.includes('kapalı')),await ev(y.s,T));
 await startDoor();
 r=await save('yanlis'); ok('wrong code',r.includes('yanlış'),r); r=await save('dogru-kod'); ok('right code',r.includes('Bağlandı'),r); await shot(o,'eklenti_ayar');
 await until(async()=>(await ev(y.s,B+'.textContent'))==='İndir'); await ev(y.s,B+'.click()'); ok('download sent',await until(async()=>(await ev(y.s,T))?.includes('başladı')),await ev(y.s,T)); ok('right link arrives',got().at(-1)?.startsWith('https://www.youtube.com/watch?v=jNQXAC9IVRw'),got().join('|')); ok('button tells',(await ev(y.s,B+'.textContent')).includes('Gönderildi')); await ev(y.s,B+'.focus()');await sleep(300);await shot(y.s,'eklenti_yt');
 await ev(y.s,'history.pushState({},"","/@kanal");document.body.append("x")'); ok('button goes away on other pages',await until(async()=>!(await ev(y.s,`!!${B}`))));
 await ev(y.s,'history.pushState({},"","/watch?v=aqz-KE-bpKQ");document.body.append("x")'); ok('button returns for the next video',await until(()=>ev(y.s,`!!${B}`))); await ev(y.s,B+'.click()'); ok('next video has its own link',await until(()=>got().at(-1)?.includes('aqz-KE-bpKQ')),got().at(-1));
 const x=await page('https://x.com/home',X); await until(()=>ev(x.s,`!!${B}`)); ok('one button for one video on X',(await ev(x.s,'document.querySelectorAll(".video-indirici-dugme").length'))===1); await ev(x.s,B+'.click()'); ok('X link',await until(()=>got().at(-1)?.startsWith('https://x.com/ali/status/111')),got().at(-1));
 const sw=await until(async()=>(await targets()).find(t=>t.type==='service_worker'&&t.url.includes(ext))); const w=await attach(sw.targetId);
 const press=u=>ev(w,`chrome.tabs.query({}).then(t=>{const x=t.find(t=>(t.url||'').startsWith(${JSON.stringify(u)}));chrome.action.onClicked.dispatch(x);return x.id})`);
 const n=got().length; await press('https://www.youtube.com/watch'); ok('toolbar icon sends the video',await until(()=>got().length===n+1),got().at(-1));
 await press('https://x.com/home'); ok('toolbar icon on a page without one video',await until(async()=>(await ev(x.s,T))?.includes('tek bir video')),await ev(x.s,T)); ok('nothing sent for it',got().length===n+1);
 const real=await page('https://www.youtube.com/watch?v=jNQXAC9IVRw'); const has=await until(()=>ev(real.s,`!!${B}`),15000); console.log((has?'ok   ':'note ')+'button on the real YouTube page  ['+(await ev(real.s,'location.host'))+']'); await sleep(1500); await ev(real.s,B+'?.focus()'); await sleep(300); await shot(real.s,'gercek_yt');
}catch(e){ok('crash',false,e.stack);}
console.log('FAILS',fails);c.kill();door?.kill();setTimeout(()=>process.exit(fails),500);
