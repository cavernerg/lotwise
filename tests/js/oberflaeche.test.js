// Statische Regeln der Oberfläche: alle Texte aus texte.js vorhanden, keine Inline-Skripte, keine style-Attribute,
// kein innerHTML, keine fremden Adressen (CSP, alles vom eigenen Server, kein CDN).
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { OBERFLAECHE } from './helfer.js';
import { T } from '../../oberflaeche/js/texte.js';

const dateien = (dir, endung) => fs.readdirSync(dir, { recursive: true }).filter(f => f.endsWith(endung)).map(f => path.join(dir, f));
const js = dateien(path.join(OBERFLAECHE, 'js'), '.js');

test('jeder benutzte Text steht in texte.js', () => {
  const fehlt = [];
  for (const f of js) {
    for (const m of fs.readFileSync(f, 'utf8').matchAll(/\bT((?:\.[a-zA-Z_][a-zA-Z0-9_]*)+)/g)) {
      let o = T;
      for (const k of m[1].slice(1).split('.')) { if (o == null || !(k in o)) { fehlt.push(path.basename(f) + ': T' + m[1]); break; } o = o[k]; }
    }
  }
  assert.deepEqual([...new Set(fehlt)], []);
});

test('keine Inline-Skripte, style-Attribute, innerHTML oder fremde Adressen', () => {
  const html = fs.readFileSync(path.join(OBERFLAECHE, 'index.html'), 'utf8');
  assert.ok(!/<script(?![^>]*\bsrc=)[^>]*>/i.test(html), 'Inline-Skript');
  assert.ok(!/\sstyle=/i.test(html), 'style-Attribut im HTML');
  assert.ok(!/\son[a-z]+=/i.test(html), 'Ereignis-Attribut im HTML');
  for (const f of js) {
    const s = fs.readFileSync(f, 'utf8');
    assert.ok(!/innerHTML|outerHTML|insertAdjacentHTML|document\.write/.test(s), 'HTML aus Text: ' + f);
    assert.ok(!/setAttribute\(\s*['"]style['"]/.test(s) && !/['"]?style['"]?\s*:/.test(s.replace(/\/\/.*$/gm, '')), 'style-Attribut: ' + f);
    assert.ok(!/https?:\/\//.test(s.replace(/\/\/.*$/gm, '').replace(/http:\/\/www\.w3\.org\/2000\/svg/g, '')), 'fremde Adresse: ' + f);
    assert.ok(!/\beval\(|new Function/.test(s), 'eval: ' + f);
  }
});

// Vorab geladen wird genau die Grundlage: was app.js selbst (und was das wieder) fest einbindet. Fehlt eins, kommt es eine Runde
// später; steht eine Seite dabei, wächst die Zahl gleichzeitiger Anfragen beim Start (test_start_anfragen.py).
test('vorab geladen wird genau die Grundlage, jede Seite in Paketen danach', async () => {
  const html = fs.readFileSync(path.join(OBERFLAECHE, 'index.html'), 'utf8');
  const vorab = [...html.matchAll(/<link rel="modulepreload" href="([^"]+)">/g)].map(m => m[1]).sort();
  const fest = new Set(), geh = rel => {
    if (fest.has(rel)) return;
    fest.add(rel);
    for (const m of fs.readFileSync(path.join(OBERFLAECHE, rel), 'utf8').matchAll(/^(?:import|export)[^;]*? from '([^']+)'/gm)) geh(path.posix.join(path.posix.dirname(rel), m[1]));
  };
  geh('js/app.js');
  assert.deepEqual(vorab, [...fest].sort());
  assert.deepEqual(vorab.filter(f => f.startsWith('js/ansichten/')), []);
  // jede übrige Datei steht in genau einem Paket von laden.js, kein Paket ist zu groß; was die Seite selbst als Skript lädt, ist schon da
  const selbst = [...html.matchAll(/<script src="([^"]+)">/g)].map(m => m[1]);
  const { REST } = await import('../../oberflaeche/js/laden.js');
  const rest = js.map(f => path.relative(OBERFLAECHE, f).replace(/\\/g, '/')).filter(f => !fest.has(f) && !selbst.includes(f)).sort();
  assert.deepEqual(REST.flat().map(n => path.posix.join('js/ansichten', n + '.js')).sort(), rest);
  assert.ok(REST.every(p => p.length <= 15));
});

test('Maske aus einem Beleg: Steuer ohne Ertrag ist ohne Brutto vorbelegt, das Netto trägt das Vorzeichen', async () => {
  const { vorbelegt } = await import('../../oberflaeche/js/ansichten/pruefung.js');
  const v = { isin: 'ZZ00AAAA0001', zahltag: '2026-01-02', brutto_eur: '100.00', kest_eur: '25.00', soli_eur: '1.38', netto_eur: '26.38' };
  const geld = x => { const { brutto, steuern, netto } = vorbelegt({ ...v, ...x }, {}); return [brutto, steuern, netto]; };
  assert.deepEqual(geld({ art: 'vorabpauschale', buchung: 'belastung' }), [undefined, undefined, -26.38]);
  assert.deepEqual(geld({ art: 'vorabpauschale', buchung: 'gutschrift', storno: true }), [undefined, undefined, 26.38]);
  assert.deepEqual(geld({ art: 'thesaurierung', buchung: 'belastung' }), [undefined, undefined, -26.38]);
  assert.deepEqual(geld({ art: 'thesaurierung', buchung: 'keine', kest_eur: null, soli_eur: null, netto_eur: null }), [undefined, undefined, 0]);
  assert.deepEqual(geld({ art: 'thesaurierung', buchung: 'gutschrift', netto_eur: '73.62' }), [100, 26.38, 73.62]);      // zahlt den Rest aus
  assert.deepEqual(geld({ art: 'dividende', buchung: 'gutschrift', netto_eur: '73.62' }), [100, 26.38, 73.62]);
  assert.equal(geld({ art: 'vorabpauschale', netto_eur: null, netto: '5.00', netto_waehrung: 'USD' })[2], undefined);    // nie als Euro
});
