// Bedien de draaiende emulator (zie server.mjs). Stappen worden op volgorde uitgevoerd:
//   gps:LAT,LON   vaste GPS-positie zetten          disc:PAD  schijf wisselen
//   r<n> / r-<n>  draaiknop n klikken (één voor één; wacht daarna en controleer met s:)
//   p             knop indrukken (Enter)            key:<toets>  andere toets
//   k:<knop>      knop van het paneel aanklikken    w<ms>     wachten
//   s:<bestand>   canvas als PNG opslaan
// Tip: de draaiknop slaat soms een stap over of zet er een extra; stap één klik per keer
// en controleer elke stap met een schermafdruk.
import path from 'node:path';
import { connect, sleep, gps, insertDisc } from './conn.mjs';
const E = await connect();
const codes = { Enter: 13, ArrowUp: 38, ArrowDown: 40, ArrowLeft: 37, ArrowRight: 39, Escape: 27, Backspace: 8 };
for (const a of process.argv.slice(2)) {
  if (a.startsWith('gps:')) { const [lat, lon] = a.slice(4).split(','); console.log(await gps(E, +lat, +lon)); }
  else if (a.startsWith('disc:')) console.log('lade:', await insertDisc(E, path.resolve(a.slice(5))));
  else if (a[0] == 'r') { await E.dial(parseInt(a.slice(1))); await sleep(700); }
  else if (a == 'p' || a.startsWith('key:')) {
    // focus via een klik op het canvas, daarna een echte toets via CDP
    const r = await E.ev(`(()=>{const c=document.querySelector('canvas');c.scrollIntoView({block:'center'});const b=c.getBoundingClientRect();return {x:b.x+b.width/2,y:b.y+b.height/2}})()`);
    if (!E._focus) { for (const t of ['mousePressed', 'mouseReleased']) await E.send('Input.dispatchMouseEvent', { type: t, x: r.x, y: r.y, button: 'left', clickCount: 1 }); E._focus = 1; await sleep(300); }
    const key = a == 'p' ? 'Enter' : a.slice(4);
    for (const t of ['keyDown', 'keyUp']) await E.send('Input.dispatchKeyEvent', { type: t, key, code: key.length == 1 ? 'Key' + key.toUpperCase() : key, windowsVirtualKeyCode: codes[key] || key.charCodeAt(0) });
    await sleep(1200);
  }
  else if (a.startsWith('k:')) { console.log(a, await E.click(a.slice(2))); await sleep(1200); }
  else if (a[0] == 'w') await sleep(parseInt(a.slice(1)));
  else if (a.startsWith('s:')) { await E.canvas(a.slice(2)); console.log('beeld', a.slice(2)); }
}
console.log(await E.status());
E.close();
