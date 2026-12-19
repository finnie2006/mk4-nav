// Verbind met een draaiende Chrome (poort 9333) en voer stappen uit.
import fs from 'node:fs';
export const sleep=ms=>new Promise(r=>setTimeout(r,ms));
export async function connect(port=9333){
  const L=await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
  const p=L.find(x=>x.type==='page'&&x.url.includes('navx'))||L.find(x=>x.type==='page');
  const sock=new WebSocket(p.webSocketDebuggerUrl); await new Promise(r=>sock.onopen=r);
  let id=0; const pend=new Map(), hs=[];
  sock.onmessage=e=>{const m=JSON.parse(e.data); if(m.id&&pend.has(m.id)){const {res,rej}=pend.get(m.id); pend.delete(m.id); m.error?rej(new Error(JSON.stringify(m.error))):res(m.result);} else hs.forEach(h=>h(m));};
  const send=(method,params={})=>new Promise((res,rej)=>{const i=++id; pend.set(i,{res,rej}); sock.send(JSON.stringify({id:i,method,params}));});
  const E={send,on:h=>hs.push(h),close:()=>sock.close()};
  E.ev=async e=>{const r=await send('Runtime.evaluate',{expression:e,returnByValue:true,awaitPromise:true}); if(r.exceptionDetails) throw new Error(JSON.stringify(r.exceptionDetails).slice(0,400)); return r.result.value;};
  E.click=async (txt,exact=true)=>E.ev(`(()=>{const b=[...document.querySelectorAll('button')].find(b=>${exact}?b.innerText.trim()==${JSON.stringify(txt)}:(b.innerText+' '+(b.title||'')+' '+(b.getAttribute('aria-label')||'')).includes(${JSON.stringify(txt)}));if(!b)return false;b.click();return true})()`);
  E.dial=async (n)=>E.ev(`(()=>{const b=[...document.querySelectorAll('button')].find(b=>(b.innerText+' '+(b.title||'')+' '+(b.getAttribute('aria-label')||'')).includes('Navigation dial'));const r=b.getBoundingClientRect();for(let i=0;i<Math.abs(${n});i++)b.dispatchEvent(new WheelEvent('wheel',{deltaY:${n}>0?100:-100,bubbles:true,cancelable:true,clientX:r.x+r.width/2,clientY:r.y+r.height/2}));return true})()`);
  E.press=async ()=>E.click('Navigation dial',false);
  E.canvas=async (file)=>{const d=await E.ev(`document.querySelector('canvas').toDataURL('image/png')`); fs.writeFileSync(file,Buffer.from(d.split(',')[1],'base64'));};
  E.status=async ()=>E.ev(`[...document.querySelectorAll('*')].map(e=>e.childNodes.length==1&&e.innerText||'').find(t=>/instructions/.test(t))||''`);
  return E;
}

// Lade: (Eject en) kaart-image erin. Werkt met elk object met send()/ev().
const DRIVE = `[...document.querySelectorAll('span')].find(s=>s.innerText==='Disc drive')?.parentElement`;
export async function insertDisc(E, path) {
  await E.ev(`(()=>{const b=[...${DRIVE}.querySelectorAll('button')].find(b=>b.innerText.trim()=='Eject');if(b)b.click();return !!b})()`);
  await sleep(2000);
  await E.send('DOM.getDocument', { depth: -1, pierce: true });
  const INP = `[...document.querySelectorAll('label')].find(b=>b.innerText.trim().startsWith('Insert map DVD')).querySelector('input')`;
  const r = await E.send('Runtime.evaluate', { expression: INP });
  await E.send('DOM.setFileInputFiles', { objectId: r.result.objectId, files: [path] });
  // setFileInputFiles alleen is niet genoeg: de app luistert pas na een expliciete change.
  await E.ev(`(()=>{${INP}.dispatchEvent(new Event('change',{bubbles:true}));return 1})()`);
  await sleep(3000);
  return E.ev(`${DRIVE}.innerText.replace(/\\n/g,' | ')`);
}
export async function fixedGps(E) {
  return E.ev(`(()=>{const s=[...document.querySelectorAll('select')].find(s=>[...s.options].some(o=>o.text=='Fixed position'));if(!s)return false;s.value=[...s.options].find(o=>o.text=='Fixed position').value;s.dispatchEvent(new Event('change',{bubbles:true}));return true})()`);
}
export async function gps(E, lat, lon) {
  return E.ev(`(()=>{const set=(lab,v)=>{const i=[...document.querySelectorAll('input[type=number]')].find(i=>(i.closest('label')||{}).innerText?.trim()==lab);const d=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value');d.set.call(i,v);i.dispatchEvent(new Event('input',{bubbles:true}));i.dispatchEvent(new Event('change',{bubbles:true}));};set('Lat',${lat});set('Lon',${lon});[...document.querySelectorAll('button')].find(b=>b.innerText.trim()=='set').click();return 'gps '+${lat}+','+${lon}})()`);
}
