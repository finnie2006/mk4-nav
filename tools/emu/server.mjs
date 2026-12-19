// Start headless Chrome met de NavX-emulator (tools.navx.bimmerz.app) en houd hem open.
// Gebruik: node tools/emu/server.mjs <kaart.iso>   (daarna tools/emu/step.mjs voor bediening)
// - Uploadblokkade: elk verzoek met body of niet-GET wordt geweigerd (guard); de emulator
//   leest de images lokaal in de browser.
// - De kaart-DVD wordt pas ná het opstarten in de lade gelegd (vóór "Power on" wordt hij genegeerd).
// - Let op: na wisselen van schijf (Eject + insert) blijft de nav oude kaartdata tonen.
//   Voor een vergelijking dus per image een verse server starten.
import { launch, guard } from './cdp.mjs';
import { insertDisc, fixedGps } from './conn.mjs';
const ROOT = new URL('../../', import.meta.url).pathname;
import path from 'node:path';
const map = process.argv[2] ? path.resolve(process.argv[2]) : null;   // CDP wil absolute paden
const sw = process.env.MK4_NAV_SW || ROOT + 'work/fw/NAV_SW(v32).iso';
const cdp = await launch({});
const st = await guard(cdp, s => console.log(new Date().toISOString(), s));
await cdp.send('Page.enable'); await cdp.send('Runtime.enable'); await cdp.send('DOM.enable');
await cdp.send('Emulation.setDeviceMetricsOverride', { width: 1400, height: 1000, deviceScaleFactor: 1, mobile: false });
await cdp.send('Page.navigate', { url: 'https://tools.navx.bimmerz.app/#/emulator' });
await new Promise(r => setTimeout(r, 6000));
console.log('pagina geladen');
const E = { send: cdp.send, ev: async e => (await cdp.send('Runtime.evaluate', { expression: e, returnByValue: true })).result.value };
for (const t of ['Emulated OS (quick)', 'MK4 (DVD)', '16:9', 'English (UK)'])
  await E.ev(`(()=>{for(const s of document.querySelectorAll('select'))for(const o of s.options)if(o.text.trim()==${JSON.stringify(t)}){s.value=o.value;s.dispatchEvent(new Event('change',{bubbles:true}));return}})()`);
const d = await cdp.send('DOM.getDocument', { depth: -1, pierce: true });
const q = await cdp.send('DOM.querySelectorAll', { nodeId: d.root.nodeId, selector: 'input[type=file][accept=".iso,.img,.bin"]' });
await cdp.send('DOM.setFileInputFiles', { nodeId: q.nodeIds[0], files: [sw] });
// Zoals in de werkende opzet: kaart ook vóór het aanzetten in het tweede iso-veld (wordt genegeerd,
// maar zonder dit bleef de pagina bij het inleggen na het opstarten hangen).
if (map) await cdp.send('DOM.setFileInputFiles', { nodeId: q.nodeIds[1], files: [map] });
await new Promise(r => setTimeout(r, 2000));
console.log('software-cd erin');
await E.ev(`[...document.querySelectorAll('button')].find(b=>b.innerText.trim()=='Power on').click()`);
console.log('aan');
await new Promise(r => setTimeout(r, 30000));
if (map) console.log('lade:', await insertDisc(E, map));
await fixedGps(E);
console.log('KLAAR', map || '(geen kaart)');
setInterval(() => console.log('verzoeken', st.doorgelaten, 'geblokkeerd', st.geblokkeerd, [...st.urls].join(',')), 60000);
process.on('SIGTERM', () => { cdp.close(); process.exit(0); });
