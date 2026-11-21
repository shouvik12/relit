// Relit page logic: pick a game file, start the engine, drive the HUD.
// GPL-2.0-or-later.
import { run } from './remaster.js';

const $ = (id) => document.getElementById(id);
const stage = $('stage');
const hpEl = $('hp'), arEl = $('ar'), amEl = $('am'), msgEl = $('msg');
let lastHud = '', started = false;

function b64(str) {
  const bin = atob(str), out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}
async function aiBytes() {
  if (/[?&]noai\b/.test(location.search)) return null; // ?noai turns the AI remaster off
  if (window.RELIT_AI) return b64(window.RELIT_AI);
  try { const r = await fetch('relit-ai.bin'); return r.ok ? new Uint8Array(await r.arrayBuffer()) : null; } catch { return null; }
}

// Freedoom (BSD) ships with Relit, so every mode starts with one click.
async function freedoomBytes() {
  if (window.RELIT_FREEDOOM) return gunzip(b64(window.RELIT_FREEDOOM));
  for (const f of ['game/freedoom1.wad', '../game/freedoom1.wad']) {
    try { const r = await fetch(f); if (r.ok) return new Uint8Array(await r.arrayBuffer()); } catch { /* try the next */ }
  }
  throw new Error('Could not load the built-in Freedoom (game/freedoom1.wad)');
}

// The arena is a Doom II level, so it plays with Freedoom: Phase 2 (BSD), also bundled.
async function freedoom2Bytes() {
  if (window.RELIT_FREEDOOM2) return gunzip(b64(window.RELIT_FREEDOOM2));
  for (const f of ['game/freedoom2.wad', '../game/freedoom2.wad']) {
    try { const r = await fetch(f); if (r.ok) return new Uint8Array(await r.arrayBuffer()); } catch { /* try the next */ }
  }
  throw new Error('Could not load the built-in Freedoom: Phase 2 (game/freedoom2.wad)');
}
async function abuseBytes() {
  if (window.RELIT_ABUSE) return gunzip(b64(window.RELIT_ABUSE));
  const r = await fetch('maps/abuse.wad');
  if (r.ok) return new Uint8Array(await r.arrayBuffer());
  throw new Error('Could not load the Abuse level (maps/abuse.wad)');
}
async function snowBytes() {
  if (window.RELIT_SNOW) return gunzip(b64(window.RELIT_SNOW));
  const r = await fetch('maps/snowmountain.wad');
  if (r.ok) return new Uint8Array(await r.arrayBuffer());
  throw new Error('Could not load Snow Mountain (maps/snowmountain.wad)');
}
async function marsBytes() {
  if (window.RELIT_MARS) return gunzip(b64(window.RELIT_MARS));
  const r = await fetch('maps/mars.wad');
  if (r.ok) return new Uint8Array(await r.arrayBuffer());
  throw new Error('Could not load Mars (maps/mars.wad)');
}
async function arenaBytes() {
  if (window.RELIT_ARENA) return gunzip(b64(window.RELIT_ARENA));
  const r = await fetch('maps/arena.wad');
  if (r.ok) return new Uint8Array(await r.arrayBuffer());
  throw new Error('Could not load the arena (maps/arena.wad)');
}

// Wrecklight: a Stunt Rally track rebuilt as a Doom II level, driven in car mode.
// Stunt Rally 3 cars, converted by tools/stuntrally-car (null = Relit's own blocky car)
async function carModelBytes(id) {
  if (!id || id === 'rammer') return null;
  const packed = window.RELIT_CARS?.[id];
  if (packed) return gunzip(b64(packed));
  const r = await fetch('maps/cars/' + id + '.rcar');
  if (r.ok) return new Uint8Array(await r.arrayBuffer());
  return null; // fall back to the blocky car rather than fail
}
async function wreckBytes() {
  if (window.RELIT_WRECK) return gunzip(b64(window.RELIT_WRECK));
  const r = await fetch('maps/wrecklight.wad');
  if (r.ok) return new Uint8Array(await r.arrayBuffer());
  throw new Error('Could not load Wrecklight (maps/wrecklight.wad)');
}

async function engineBytes() {
  if (window.RELIT_WASM) {
    const bin = atob(window.RELIT_WASM), out = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
  }
  const r = await fetch('doom.wasm');
  if (!r.ok) throw new Error('Could not load the engine (doom.wasm)');
  return new Uint8Array(await r.arrayBuffer());
}

// ---- bundled extra levels ----------------------------------------------
// The Quake levels ship as a PWAD (a Doom add-on file). Relit appends its lumps to
// the player's game file in memory; the engine and the 3D renderer both use the last
// copy of a lump name, so the bundled E1M1-E1M8 replace the game's own for this session,
// and finishing one Quake level leads straight into the next.
async function gunzip(bytes) {
  const ds = new DecompressionStream('gzip');
  const buf = await new Response(new Blob([bytes]).stream().pipeThrough(ds)).arrayBuffer();
  return new Uint8Array(buf);
}
async function slipgateBytes() {
  if (window.RELIT_SLIPGATE) return gunzip(b64(window.RELIT_SLIPGATE));
  // the whole of episode 1 when it's there, otherwise just the Slipgate
  for (const f of ['maps/quake-e1.wad', 'maps/slipgate.wad']) {
    const r = await fetch(f);
    if (r.ok) return new Uint8Array(await r.arrayBuffer());
  }
  throw new Error('Could not load the Quake levels (maps/quake-e1.wad)');
}
function appendPwad(base, pwad) {
  const bv = new DataView(base.buffer, base.byteOffset, base.byteLength);
  const pv = new DataView(pwad.buffer, pwad.byteOffset, pwad.byteLength);
  const bn = bv.getInt32(4, true), bdir = bv.getInt32(8, true);
  const pn = pv.getInt32(4, true), pdir = pv.getInt32(8, true);
  let dataLen = 0;
  for (let i = 0; i < pn; i++) dataLen += pv.getInt32(pdir + i * 16 + 4, true);
  const out = new Uint8Array(base.byteLength + dataLen + (bn + pn) * 16);
  out.set(base, 0);
  const ov = new DataView(out.buffer);
  let at = base.byteLength;
  const dirAt = base.byteLength + dataLen;
  out.set(base.subarray(bdir, bdir + bn * 16), dirAt);
  for (let i = 0; i < pn; i++) {
    const e = pdir + i * 16, pos = pv.getInt32(e, true), size = pv.getInt32(e + 4, true);
    out.set(pwad.subarray(pos, pos + size), at);
    const d = dirAt + (bn + i) * 16;
    ov.setInt32(d, size ? at : 0, true); ov.setInt32(d + 4, size, true);
    out.set(pwad.subarray(e + 8, e + 16), d + 8);
    at += size;
  }
  ov.setInt32(4, bn + pn, true); ov.setInt32(8, dirAt, true);
  return out;
}
// A tiny PWAD that reuses one lump's data under other names: the Quake levels all
// play the campaign's opening track (D_E1M1), which suits short videos.
function lumpData(bytes, name) {
  const v = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const n = v.getInt32(4, true), dir = v.getInt32(8, true);
  let found = null;
  for (let i = 0; i < n; i++) {
    let s = '';
    for (let k = 0; k < 8; k++) { const c = bytes[dir + i * 16 + 8 + k]; if (!c) break; s += String.fromCharCode(c); }
    if (s.toUpperCase() === name) { const p = v.getInt32(dir + i * 16, true); found = bytes.subarray(p, p + v.getInt32(dir + i * 16 + 4, true)); }
  }
  return found; // the last copy wins, as in the engine
}
// Music for Quake levels 1-8: the fastest, busiest tracks in the game file
const QUAKE_MUSIC = ['D_E1M1', 'D_E4M2', 'D_E3M4', 'D_E2M9', 'D_E3M9', 'D_E4M5', 'D_E3M2', 'D_E3M7'];
function aliasPwad(data, names) {
  const out = new Uint8Array(12 + data.length + names.length * 16), v = new DataView(out.buffer);
  out.set([80, 87, 65, 68]); v.setInt32(4, names.length, true); v.setInt32(8, 12 + data.length, true);
  out.set(data, 12);
  names.forEach((nm, i) => {
    const d = 12 + data.length + i * 16;
    v.setInt32(d, 12, true); v.setInt32(d + 4, data.length, true);
    for (let k = 0; k < nm.length; k++) out[d + 8 + k] = nm.charCodeAt(k);
  });
  return out;
}
function hasLump(bytes, name) {
  const v = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const n = v.getInt32(4, true), dir = v.getInt32(8, true);
  for (let i = 0; i < n; i++) {
    let s = '';
    for (let k = 0; k < 8; k++) { const c = bytes[dir + i * 16 + 8 + k]; if (!c) break; s += String.fromCharCode(c); }
    if (s.toUpperCase() === name) return true;
  }
  return false;
}
const levelNote = () => {
  const quake = document.querySelector('input[name=level]:checked').value === 'slipgate';
  $('levelnote').hidden = !quake; $('quakemaps').hidden = !quake;
  $('arenanote').hidden = document.querySelector('input[name=level]:checked').value !== 'arena';
  const wreck = document.querySelector('input[name=level]:checked').value === 'wreck';
  $('wrecknote').hidden = !wreck; $('carpick').hidden = !wreck; $('keys').hidden = wreck; $('carkeys').hidden = !wreck;
};
document.querySelectorAll('input[name=level]').forEach((r) => r.addEventListener('change', levelNote));

function showError(msg) {
  $('load').hidden = false;
  $('barfill').style.width = '0';
  $('loadmsg').innerHTML = '';
  const s = document.createElement('span'); s.className = 'err'; s.textContent = msg; $('loadmsg').append(s);
  $('pick').disabled = false; $('play').disabled = false;
}

async function start(name, wadBytes) {
  if (started) return;
  started = true;
  $('pick').disabled = true; $('play').disabled = true; $('load').hidden = false;
  const skill = +document.querySelector('input[name=skill]:checked').value;
  const level = document.querySelector('input[name=level]:checked').value;
  let map = 1;
  try {
    if (level === 'slipgate') {
      if (!hasLump(wadBytes, 'E1M1')) throw new Error('the Quake level needs a Doom 1-style file such as freedoom1.wad or doom.wad, not a Doom II one');
      $('loadmsg').textContent = 'Opening the Slipgate…';
      const quake = await slipgateBytes();
      wadBytes = appendPwad(wadBytes, quake);
      // an upbeat track of the game's own for each level (falls back to E1M1's if the file lacks it)
      const theme = lumpData(wadBytes, 'D_E1M1');
      QUAKE_MUSIC.forEach((src, i) => {
        const tune = lumpData(wadBytes, src) || theme;
        if (tune && i > 0) wadBytes = appendPwad(wadBytes, aliasPwad(tune, ['D_E1M' + (i + 1)]));
      });
      map = +document.querySelector('input[name=qmap]:checked').value;
      if (!hasLump(quake, 'E1M' + map)) map = 1;  // only the Slipgate is bundled
    }
    if (level === 'arena') {
      if (!hasLump(wadBytes, 'MAP01')) throw new Error('the arena needs a Doom II-style file such as freedoom2.wad or doom2.wad, for its monsters and the super shotgun');
      $('loadmsg').textContent = 'Opening the arena…';
      wadBytes = appendPwad(wadBytes, await arenaBytes());
      map = 7;
      // same as the Quake levels: the campaign's opening track (MAP01's) plays in the arena
      const theme = lumpData(wadBytes, 'D_RUNNIN');
      if (theme) wadBytes = appendPwad(wadBytes, aliasPwad(theme, ['D_SHAWN']));
    }
    if (level === 'snow') {
      if (!hasLump(wadBytes, 'E1M1')) throw new Error('Snow Mountain needs a Doom 1-style file such as freedoom1.wad, not a Doom II one');
      $('loadmsg').textContent = 'Heading into the mountain…';
      wadBytes = appendPwad(wadBytes, await snowBytes());
    }
    if (level === 'mars') {
      if (!hasLump(wadBytes, 'E1M1')) throw new Error('Mars needs a Doom 1-style file such as freedoom1.wad, not a Doom II one');
      $('loadmsg').textContent = 'Landing at Tharsis Outpost…';
      wadBytes = appendPwad(wadBytes, await marsBytes());
    }
    if (level === 'abuse') {
      // its walls are Abuse's own tiles, added on top of Freedoom's texture list, so it needs the built-in Freedoom
      if (!hasLump(wadBytes, 'FREEDOOM') || !hasLump(wadBytes, 'E1M1')) throw new Error('the Abuse level adds its art on top of Freedoom, so play it with the built-in Freedoom (remove your own .wad)');
      $('loadmsg').textContent = 'Dropping into the Abuse base…';
      wadBytes = appendPwad(wadBytes, await abuseBytes());
    }
    if (level === 'wreck') {
      if (!hasLump(wadBytes, 'MAP01')) throw new Error('Wrecklight needs a Doom II-style file such as freedoom2.wad or doom2.wad, for its monsters');
      $('loadmsg').textContent = 'Starting the engine…';
      wadBytes = appendPwad(wadBytes, await wreckBytes());
      map = 7; // Doom II's MAP07: the gate opens when the last mancubus dies
      const theme = lumpData(wadBytes, 'D_RUNNIN');
      if (theme) wadBytes = appendPwad(wadBytes, aliasPwad(theme, ['D_SHAWN']));
    }
    const wasmBytes = await engineBytes();
    const ai = await aiBytes();
    await run({
      stage, canvas: $('gl'), weaponCanvas: $('weapon'), fbCanvas: $('fb'),
      wasmBytes, wadBytes, skill, map, aiBytes: ai, car: level === 'wreck', atmosphere: level === 'mars' ? 'mars' : null,
      carModel: level === 'wreck' ? await carModelBytes(document.querySelector('input[name=car]:checked')?.value) : null,
      onDrive: (on) => { document.body.classList.toggle('driving', on); $('torch').textContent = on ? 'Headlights' : 'Flashlight'; }, noAO: /[?&]noao\b/.test(location.search),
      onAI: (done, total) => {
        const el = $('aistat');
        el.textContent = `AI remastering art · ${done} / ${total}`;
        el.classList.toggle('off', done >= total);
      },
      toggle: $('toggle'), torchButton: $('torch'),
      onTorch: (on) => $('torch').setAttribute('aria-pressed', on),
      buttons: document.querySelectorAll('.touch button, #menuBtn'),
      onProgress: (msg, f) => { $('loadmsg').textContent = msg; $('barfill').style.width = (f * 100) + '%'; },
      onView: (v) => stage.classList.toggle('view-fb', v === 'fb'),
      onMode: (m) => $('toggle').setAttribute('aria-pressed', m === '1993'),
      onLock: (on) => $('hint').classList.toggle('off', on),
      onMessage: (m) => { msgEl.textContent = m; msgEl.style.opacity = 1; },
      onCrash: (err, log) => { console.error(err, log); },
      onQuit: () => location.reload(),  // back to the start screen
      status: (fps) => { $('fps').textContent = fps + ' fps'; },
      hud: function hud(P, msgAge) {
        const ammo = P[9] < 0 ? '–' : P[9] | 0;
        const key = `${P[6]}|${P[7]}|${ammo}|${P[24]}${P[25]}${P[26]}`;
        if (key !== lastHud) {
          lastHud = key;
          hpEl.querySelector('b').textContent = Math.max(0, P[6] | 0); hpEl.classList.toggle('low', P[6] < 26);
          arEl.querySelector('b').textContent = P[7] | 0;
          amEl.querySelector('b').textContent = ammo; amEl.classList.toggle('low', P[9] >= 0 && P[9] < 10);
          $('kb').classList.toggle('on', !!P[24]); $('ky').classList.toggle('on', !!P[25]); $('kr').classList.toggle('on', !!P[26]);
        }
        if (level === 'wreck' && document.body.classList.contains('driving')) {
          const left = P[45] | 0, rockets = P[37] | 0, kmh = Math.round(P[46] * 35 / 24 * 3.6), fk = `${left}|${rockets}|${kmh}`;
          if (fk !== hud.foes) {
            hud.foes = fk; const el = $('foes'); el.hidden = false;
            el.textContent = (left ? `Mancubi left: ${left}` : 'Gate open: cross the finish line') + ` · Rockets ${rockets} · ${kmh} km/h`;
            el.classList.toggle('done', !left);
          }
          if (!hud.told) { hud.told = true; msgEl.textContent = 'Wreck every mancubus to open the gate before the finish line. Space fires the roof gun, F the rockets.'; msgEl.style.opacity = 1; hud.toldAt = performance.now(); }
          if (performance.now() - hud.toldAt < 9000) return;
        } else if (level === 'wreck') { $('foes').hidden = true; hud.foes = ''; }
        if (level === 'arena') {
          const left = Math.max(0, (P[28] | 0) - (P[27] | 0)), fk = left + '|' + (P[28] | 0);
          if (fk !== hud.foes) {
            hud.foes = fk; const el = $('foes'); el.hidden = false;
            el.textContent = left ? `Monsters left: ${left} / ${P[28] | 0}` : 'Arena clear! Exit pad at the north end is open';
            el.classList.toggle('done', !left);
          }
          if (!hud.told) { hud.told = true; msgEl.textContent = 'Kill every mancubus to open the exit pad at the north end. Silver pads launch you; red pads teleport.'; msgEl.style.opacity = 1; hud.toldAt = performance.now(); }
          if (performance.now() - hud.toldAt < 9000) return;
        }
        if (msgAge > 3500) msgEl.style.opacity = 0;
      },
    });
    $('start').hidden = true;
    setTimeout(() => $('thint').classList.add('off'), 6000);
  } catch (err) {
    started = false;
    showError('Couldn\'t start: ' + (err.message || err) + '.');
  }
}

async function fromFile(file) {
  if (!file) return;
  if (!/\.wad$/i.test(file.name)) { showError('Pick a .wad file, for example freedoom1.wad.'); return; }
  $('load').hidden = false; $('loadmsg').textContent = 'Reading ' + file.name + '…';
  start(file.name, new Uint8Array(await file.arrayBuffer()));
}

$('pick').addEventListener('click', () => $('wadfile').click());
$('wadfile').addEventListener('change', (e) => fromFile(e.target.files[0]));

// drag and drop anywhere on the start screen
const startEl = $('start');
['dragenter', 'dragover'].forEach((n) => startEl.addEventListener(n, (e) => { e.preventDefault(); startEl.classList.add('drop'); }));
['dragleave', 'drop'].forEach((n) => startEl.addEventListener(n, (e) => { e.preventDefault(); if (n === 'dragleave' && startEl.contains(e.relatedTarget)) return; startEl.classList.remove('drop'); }));
startEl.addEventListener('drop', (e) => fromFile(e.dataTransfer.files[0]));

// Exit: back to the start screen at any time, dead or alive
$('exit').addEventListener('click', () => location.reload());

// one-click play with the built-in Freedoom
$('play').addEventListener('click', async () => {
  $('load').hidden = false; $('loadmsg').textContent = 'Loading Freedoom…';
  const arena = ['arena', 'wreck'].includes(document.querySelector('input[name=level]:checked').value);
  try { start(arena ? 'freedoom2.wad' : 'freedoom1.wad', await (arena ? freedoom2Bytes : freedoomBytes)()); } catch (err) { showError(err.message + '.'); }
});
