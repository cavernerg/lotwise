// Diagramme: Fläche zwischen zwei Linien, Abstand der Beschriftungen, viele Linien, Balkenpaare
import test from 'node:test';
import assert from 'node:assert/strict';
import { abstandHalten, balken, flaechen, linien, naechste, stuetzen, strichProbe, vieleLinien, zweiZeilen } from '../../oberflaeche/js/ui/diagramme.js';
import { VERBORGEN, kompakt, pct } from '../../oberflaeche/js/format.js';

// Das Nötigste vom DOM: Knoten mit Attributen, Klassen und Ereignissen, ohne Layout (jede Box ist 800 x 400 groß)
class Knoten {
  constructor(tag) { this.tag = tag; this.attr = {}; this.kinder = []; this.eltern = null; this.hoerer = {}; this.stil = {}; this.clientWidth = 800; this.style = { setProperty: (k, v) => { this.stil[k] = v; } }; }
  get classList() {
    const l = () => (this.attr.class || '').split(' ').filter(Boolean), setze = x => { this.attr.class = x.join(' '); };
    return { contains: k => l().includes(k), add: k => setze([...new Set([...l(), k])]), remove: k => setze(l().filter(x => x !== k)), toggle: (k, an = !l().includes(k)) => setze(an ? [...new Set([...l(), k])] : l().filter(x => x !== k)) };
  }
  setAttribute(k, v) { this.attr[k] = String(v); }
  append(...ks) { for (const k of ks) { if (k.eltern) k.eltern.kinder = k.eltern.kinder.filter(x => x !== k); k.eltern = this; this.kinder.push(k); } }
  replaceChildren() { for (const k of this.kinder) k.eltern = null; this.kinder = []; }
  addEventListener(art, f) { this.hoerer[art] = f; }
  getBoundingClientRect() { return { left: 0, top: 0, width: 800, height: 400 }; }
  get textContent() { return this.text ?? this.kinder.map(k => k.textContent).join(''); }
  alle(klasse) { return this.kinder.flatMap(k => [...(k.attr && (k.attr.class || '').split(' ').includes(klasse) ? [k] : []), ...(k.alle ? k.alle(klasse) : [])]); }
}
const blase = new Knoten('div');
Object.assign(globalThis, { Node: Knoten, innerWidth: 1440, innerHeight: 900,
  getComputedStyle: () => ({ getPropertyValue: () => '' }),
  document: { createElement: t => t === 'canvas' ? { getContext: () => ({ measureText: x => ({ width: String(x).length * 6 }) }) } : new Knoten(t), createElementNS: (_, t) => new Knoten(t), createTextNode: t => Object.assign(new Knoten('#text'), { text: t }), getElementById: () => blase } });

test('Fläche: am Schnittpunkt wechselt sie von Plus nach Minus', () => {
  const f = flaechen([10, 20, 0], [10, 10, 10]);
  assert.deepEqual(f.map(x => x.plus), [true, false]);
  assert.deepEqual(f[0].punkte, [[0, 10], [1, 20], [1.5, 10], [1.5, 10], [1, 10], [0, 10]]);
  assert.deepEqual(f[1].punkte, [[1.5, 10], [2, 0], [2, 10], [1.5, 10]]);
});
test('Fläche: Lücken trennen, gleiche Linien ergeben keine', () => {
  assert.deepEqual(flaechen([1, 1], [1, 1]), []);
  assert.deepEqual(flaechen([2, 2, null, 2, 2], [1, 1, 1, 1, 1]).map(f => f.punkte.length), [4, 4]);
});
test('Beschriftungen am Linienende halten Abstand und bleiben im Bild', () => {
  assert.deepEqual(abstandHalten([[50, 'b'], [48, 'a'], [120, 'c']], 16, 200).map(x => x[0]), [48, 64, 120]);
  assert.deepEqual(abstandHalten([[100, 'a'], [100, 'b']], 16, 100).map(x => x[0]), [84, 100]);
});

test('Stützstellen: der höchste und der tiefste Tag fehlen nie, Lücken trennen', () => {
  const w = Array.from({ length: 1000 }, (_, i) => i % 7); w[501] = 90; w[733] = -90;
  const [l] = stuetzen(w, 5);
  assert.ok(l.includes(501) && l.includes(733) && l[0] === 0 && l.at(-1) === 999 && l.length <= 202);
  assert.ok(l.every((x, i) => !i || x > l[i - 1]));
  assert.deepEqual(stuetzen([null, 1, 2, null, null, 3, null, 4, 5], 1), [[1, 2], [5], [7, 8]]);
  assert.deepEqual(stuetzen([null, null]), []);
});
test('Nächste Linie: Lücken zählen nicht, und die bisherige bleibt im Gedränge', () => {
  assert.equal(naechste([10, null, 50], 48), 2);
  assert.equal(naechste([10, 12], 11.5, 0), 0);        // nur 1 px näher: kein Wechsel
  assert.equal(naechste([10, 20], 19, 0), 1);
  assert.equal(naechste([null, 20], 0, 0), 1);         // die bisherige ist an dem Tag zu Ende
  assert.equal(naechste([null, null], 5), -1);
});

const X = ['2026-01-05', '2026-01-06', '2026-01-07', '2026-01-08', '2026-01-09'], p = v => Math.round(v * 100) + ' %';
const REIHEN = [{ schluessel: 'alles', name: 'Alles zusammen', gesamt: true, werte: [0, .1, .1, .1, .2] }, { schluessel: 'a', name: 'Nordlicht', werte: [0, .5, null, .4, .6], marken: [{ i: 0, form: 'auf' }, { i: 2, form: 'ab' }] },
  { schluessel: 'b', name: 'Kranich', werte: [null, 0, -.2, -.3, null] }];
function bild(mehr = {}, box = new Knoten('div')) {
  const ruf = [], b = vieleLinien(box, { x: X, linien: REIHEN, index: { name: 'Weltindex', werte: [0, .1, .2, .2, .3] }, gewaehlt: null, geheftet: [], fmt: p, titel: '3 Linien', tip: (i, s) => [i + ':' + s],
    beiHervor: s => ruf.push(['hervor', s]), beiWahl: s => ruf.push(['wahl', s]), ...mehr });
  const taste = key => box.onkeydown({ key, preventDefault() {}, stopPropagation() {} });
  return { box, ruf, taste, hervor: b.hervor, hell: () => box.alle('hervor').map(k => k.attr['data-schluessel']), namen: () => box.alle('ende').map(k => k.textContent), g: box.kinder[0] };
}
test('Viele Linien: Lücken bleiben offen, null hat die kräftige Linie, Namen nur an den wichtigen', () => {
  const b = bild();
  assert.equal(b.box.alle('ln-viele').length, 2);
  assert.equal(b.box.alle('ln-viele')[0].attr.d.match(/M/g).length, 2);      // Bestand zwischendurch null: zwei Stücke
  assert.deepEqual(b.namen(), ['Weltindex', 'Alles zusammen']);
  const texte = b.g.kinder.filter(k => k.tag === 'text'), null0 = texte.find(t => t.textContent === '0 %');
  assert.equal(b.g.kinder.find(k => k.tag === 'line' && k.attr.class === 'achse').attr.y1, String(null0.attr.y - 4));
  assert.match(b.box.attr['aria-label'], /^3 Linien: Alles zusammen, vom 05\.01\.2026 bis 09\.01\.2026: am Anfang 0 %, am Ende 20 %/);
  assert.equal(b.box.alle('gedimmt').length, 0);
});
test('Achse: Jede Zahl steht so da, wie ihre Linie liegt, nie gröber gerundet als der Abstand', () => {
  const zahlen = (hoch, tief, fmt, viele) => { const box = new Knoten('div'), werte = [tief, hoch, tief];
    if (viele) vieleLinien(box, { x: X.slice(0, 3), linien: [{ schluessel: 'a', name: 'A', werte }], gewaehlt: null, fmt, tip: () => '' });
    else linien(box, { x: X.slice(0, 3), unterNull: true, hoehe: 220, reihen: [{ werte, farbe: 's2' }], fmt, tip: () => '' });
    return box.kinder[0].kinder.filter(k => k.tag === 'text' && k.attr['text-anchor'] === 'end').map(k => k.textContent.replace(/\u00a0/g, ' ')); };
  assert.deepEqual(zahlen(14000, 0, kompakt, true), ['0 €', '5.000 €', '10 Tsd. €', '15 Tsd. €']);
  assert.deepEqual(zahlen(1.4e6, 0, kompakt, true), ['0 €', '500 Tsd. €', '1,0 Mio. €', '1,5 Mio. €']);
  assert.deepEqual(zahlen(0, -.009, v => pct(v)), ['−1,0 %', '−0,5 %', '0,0 %']);
  assert.deepEqual(zahlen(0, -.0015, v => pct(v)), ['−0,1 %', '0,0 %']);
  assert.deepEqual(zahlen(0, -.0004, v => pct(v)), ['0,0 %']);
  assert.deepEqual(zahlen(2, 0, kompakt), ['0 €', '1 €', '2 €']);
  for (let i = 0; i < 400; i++) {
    const hoch = 10 ** (i / 50), lage = zahlen(hoch, 0, kompakt, i % 2);
    assert.equal(new Set(lage).size, lage.length, `${hoch}: ${lage}`);
    if (hoch < 9000) continue;
    const wert = lage.map(t => parseFloat(t.replace(/\./g, '').replace(',', '.')) * (/Mio/.test(t) ? 1e6 : /Tsd/.test(t) ? 1e3 : 1)), st = wert[1] - wert[0];
    assert.ok(wert.every((w, j) => Math.abs(w - j * st) < 1e-3 * st), `${hoch}: ${lage}`);
  }
});
test('Viele Linien: Hervorheben von außen dimmt die übrigen und ruft nicht zurück', () => {
  const b = bild();
  b.hervor('b');
  assert.deepEqual(b.hell(), ['b']);
  assert.ok(b.g.classList.contains('gedimmt') && b.namen().includes('Kranich'));
  b.hervor('gibt es nicht');
  assert.deepEqual([b.hell(), b.g.classList.contains('gedimmt'), b.ruf], [[], false, []]);
  assert.equal(b.box.alle('ln-viele').length, 2);                            // steht wieder bei den übrigen
});
test('Viele Linien: Maus hebt die nächste hervor, Klick wählt sie, ein zweiter hebt die Wahl auf', () => {
  const b = bild(), oben = { clientX: 700, clientY: 0 };
  b.g.hoerer.pointermove(oben); b.g.hoerer.click(oben);
  assert.deepEqual(b.ruf, [['hervor', 'a'], ['wahl', 'a']]);
  const c = bild({ gewaehlt: 'a' }, b.box);                                  // Neuzeichnen: Hervorgehobenes und Fadenkreuz bleiben
  assert.deepEqual([c.hell(), blase.hidden, c.ruf], [['a'], false, []]);
  assert.equal(c.box.alle('ln-wahl').length, 1);
  assert.deepEqual([c.box.alle('marke-auf').length, c.box.alle('marke-ab').length], [1, 0]);   // am 07.01. gibt es keinen Wert
  c.g.hoerer.click(oben);
  assert.deepEqual(c.ruf, [['wahl', null]]);
  c.g.hoerer.pointerleave();
  assert.deepEqual([c.ruf.at(-1), blase.hidden], [['hervor', null], true]);
  assert.ok(c.g.classList.contains('gedimmt'));                              // die ausgewählte bleibt vorn
});
test('Viele Linien: ohne Maus', () => {
  const b = bild();
  b.taste('Home');
  assert.deepEqual([b.ruf, blase.textContent], [[['hervor', 'alles']], '0:alles']);
  b.taste('ArrowRight');                                                     // letzter Tag: „b“ ist zu Ende
  b.taste('ArrowDown'); assert.deepEqual(b.hell(), ['alles']);
  b.taste('ArrowUp'); assert.deepEqual(b.hell(), ['a']);
  b.taste('ArrowUp'); assert.deepEqual(b.hell(), ['a']);
  b.taste('Enter'); assert.deepEqual(b.ruf.at(-1), ['wahl', 'a']);
  b.taste('Escape'); assert.deepEqual([b.hell(), blase.hidden], [[], true]);
});
test('Viele Linien: Angeheftete haben je eine Strichart, höchstens vier; Beträge bleiben verborgen', () => {
  const l = Array.from({ length: 50 }, (_, i) => ({ schluessel: 'k' + i, name: 'Kauf ' + i, werte: [0, i, i, i, i], gesamt: !i }));
  const b = bild({ linien: l, index: null, geheftet: ['k1', 'k2', 'k3', 'k4', 'k5'] });
  assert.deepEqual([1, 2, 3, 4, 5].map(i => b.box.alle('ln-heft-' + i).length), [1, 1, 1, 1, 0]);
  assert.deepEqual([b.namen().length, b.box.alle('ln-viele').length, b.box.alle('dicht').length], [5, 45, 1]);
  VERBORGEN.an = true;
  try { assert.doesNotMatch(bild({ fmt: v => v + ' €' }).box.attr['aria-label'], /€/); } finally { VERBORGEN.an = false; }
});
test('Viele Linien: Eine Strichart läuft entlang der Zeit, auch wenn die Linie jeden Tag auf und ab geht', () => {
  const x = Array.from({ length: 200 }, (_, i) => new Date(Date.UTC(2025, 0, 1 + i)).toISOString().slice(0, 10)), zacken = x.map((_, i) => i % 2 ? .3 : 0);
  const l = ['a', 'b', 'c', 'd'].map(k => ({ schluessel: k, name: k, werte: zacken }));
  const b = bild({ x, linien: l, index: null, geheftet: ['a', 'b', 'c', 'd'] });
  const stuecke = nr => b.box.alle('ln-heft-' + nr)[0].attr.d.split('M').slice(1).map(s => { const p = s.split('L').map(z => +z.split(' ')[0]); return [p[0], p.at(-1)]; });
  for (const [nr, laenge, luecke] of [[1, 22, 6], [2, 3, 4], [4, 8, 5]]) {
    const s = stuecke(nr).slice(0, 6);
    for (let i = 0; i < 5; i++) assert.ok(Math.abs(s[i][1] - s[i][0] - laenge) < .15 && Math.abs(s[i + 1][0] - s[i][1] - luecke) < .15, nr + ': ' + s[i]);
    assert.equal(strichProbe(nr - 1).kinder[0].attr['stroke-dasharray'], laenge + ' ' + luecke);        // in der Liste dieselbe
  }
  // die Säume liegen unter allen kräftigen Linien, sonst schnitte eine die andere an
  const vorn = b.g.kinder.find(k => k.tag === 'g' && k.alle('ln-hof').length).kinder.map(k => k.attr.class);
  assert.ok(vorn.lastIndexOf('ln-hof') < vorn.findIndex(k => k.startsWith('ln-heft')));
});
test('Lange Namen am Linienende stehen in zwei Zeilen und halten Abstand', () => {
  assert.deepEqual(zweiZeilen('Polarstern Software Inc.', 14), ['Polarstern', 'Software Inc.']);
  assert.deepEqual(zweiZeilen('Kupferberg 2,5 % Anleihe 2016/2030', 14), ['Kupferberg', '2,5 % Anleihe…']);
  assert.deepEqual(zweiZeilen('Muster-Weltindex', 14), ['Muster-', 'Weltindex']);
  assert.deepEqual([zweiZeilen('Nordlicht', 14), zweiZeilen('Donaudampfschifffahrt', 10)], [['Nordlicht'], ['Donaudamp…']]);
  assert.deepEqual(abstandHalten([[50, 2], [48, 1]], (a, b) => a[1] + b[1] + 10, 200).map(z => z[0]), [48, 61]);
  assert.deepEqual(abstandHalten([[100, 2], [100, 1]], (a, b) => a[1] + b[1] + 10, 100).map(z => z[0]), [87, 100]);
});
test('Unter null reicht das Bild nur so weit wie die Linie', () => {
  const zahlen = werte => { const box = new Knoten('div'); linien(box, { x: X, unterNull: true, reihen: [{ werte, farbe: 's2' }], fmt: v => String(v), tip: () => '' }); return box.kinder[0].kinder.filter(k => k.tag === 'text' && !/[a-z]/i.test(k.textContent)).map(k => k.textContent); };
  assert.deepEqual(zahlen([0, -1000, 9000, 20000, 28000]).slice(0, 2), ['0', '10000']);                // nicht „−10000“ für ein paar Euro
  assert.deepEqual(zahlen([3]).at(0), '0');                                                            // ein einziger Tag
  assert.deepEqual(zahlen([0, -9000, 9000, 20000, 28000]).slice(0, 2), ['-10000', '0']);
});
test('Linien unter null: Fläche bis zur Nulllinie, null steht oben', () => {
  const box = new Knoten('div');
  linien(box, { x: X, unterNull: true, reihen: [{ werte: [0, -.1, -.3, -.2, -.1], farbe: 's2' }], flaeche: { oben: 0 }, fmt: p, tip: () => '' });
  assert.equal(box.alle('fl-minus').length, 1);
  const linie = box.kinder[0].kinder.find(k => k.attr.class === 'achse');
  assert.equal(linie.attr.y1, '10');                                         // oberster Rand des Bildes
  assert.equal(box.kinder[0].kinder.filter(k => k.tag === 'text')[0].textContent, '-30 %');
});
test('Balkenpaare: beide auf derselben Nulllinie und im selben Maß, der zweite grau', () => {
  const box = new Knoten('div'), breite = b => [b.stil.left, b.stil.width].map(parseFloat).map(Math.round);
  balken(box, [{ name: '2025', wert: .1, inhalt: '+10 %', wert2: .3, inhalt2: '+30 %' }, { name: '2024', wert: -.1, inhalt: '−10 %', wert2: 0, inhalt2: '0 %' }, { name: '2023', wert: .2, inhalt: '+20 %', wert2: null }], { paare: true, namen: ['Dein Depot', 'Weltindex'] });
  assert.deepEqual(box.alle('b-neutral').map(breite), [[25, 75], [25, 0]]);
  assert.deepEqual([box.alle('b-s1').map(breite), box.alle('b-neg').map(breite)], [[[25, 25], [25, 50]], [[0, 25]]]);
  assert.deepEqual(box.alle('wer').map(k => k.textContent), ['Dein Depot', 'Weltindex', 'Dein Depot', 'Weltindex', 'Dein Depot']);
  assert.ok(box.classList.contains('paare') && box.alle('doppelt').length === 2);
  balken(box, [{ name: 'x', wert: 1, inhalt: '1' }]);
  assert.ok(!box.classList.contains('paare') && !box.alle('null').length);
});
