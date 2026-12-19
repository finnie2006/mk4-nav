// Minimale CDP-client: start Chrome headless, geeft send()/on() terug.
import { spawn } from 'node:child_process';
import fs from 'node:fs';
export async function launch({port=9333, headless=true, profile=process.env.MK4_EMU_PROFILE || new URL('../../work/emu/profile',import.meta.url).pathname}={}) {
  const args=[`--remote-debugging-port=${port}`,`--user-data-dir=${profile}`,'--no-first-run','--no-default-browser-check',
    '--window-size=1400,1000','--disable-background-timer-throttling','--disable-renderer-backgrounding'];
  if (headless) args.push('--headless=new');
  const proc=spawn('/usr/bin/google-chrome',[...args,'about:blank'],{stdio:'ignore'});
  let ws;
  for (let i=0;i<50;i++){ try{ const r=await fetch(`http://127.0.0.1:${port}/json/list`); const L=await r.json(); const p=L.find(x=>x.type==='page'); if(p){ws=p.webSocketDebuggerUrl;break;} }catch{} await new Promise(r=>setTimeout(r,200)); }
  const sock=new WebSocket(ws); await new Promise(r=>sock.onopen=r);
  let id=0; const pend=new Map(), handlers=[];
  sock.onmessage=e=>{const m=JSON.parse(e.data); if(m.id&&pend.has(m.id)){const {res,rej}=pend.get(m.id); pend.delete(m.id); m.error?rej(new Error(JSON.stringify(m.error))):res(m.result);} else handlers.forEach(h=>h(m));};
  const send=(method,params={})=>new Promise((res,rej)=>{const i=++id; pend.set(i,{res,rej}); sock.send(JSON.stringify({id:i,method,params}));});
  return {send,on:h=>handlers.push(h),close:()=>{sock.close(); proc.kill();},proc};
}
export async function guard(cdp, log) {
  // Blokkeer alles met een body of een niet-GET-methode, en tel verstuurde bytes.
  await cdp.send('Fetch.enable',{patterns:[{urlPattern:'*',requestStage:'Request'}]});
  const st={geblokkeerd:0,doorgelaten:0,urls:new Set()};
  cdp.on(async m=>{ if(m.method!=='Fetch.requestPaused') return;
    const r=m.params.request; const body=r.postData||r.hasPostData;
    if (r.method!=='GET' && r.method!=='HEAD' || body) { st.geblokkeerd++; log(`GEBLOKKEERD ${r.method} ${r.url}`); await cdp.send('Fetch.failRequest',{requestId:m.params.requestId,errorReason:'BlockedByClient'}); }
    else { st.doorgelaten++; st.urls.add(new URL(r.url).origin); await cdp.send('Fetch.continueRequest',{requestId:m.params.requestId}); } });
  return st;
}
