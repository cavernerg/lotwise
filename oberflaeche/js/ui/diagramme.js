// Diagramme als SVG. Farben über Klassen (s1, s2, s3, neutral), nie über style-Attribute.
import { el, ersetze, svg } from '../dom.js';
import { ttWeg, ttZeigen } from './tooltip.js';
import { VERBORGEN, datum } from '../format.js';
import { T } from '../texte.js';
import { leereAnsicht } from './bausteine.js';

const MONAT = () => T.format.monatKurz;
const ord = s => Date.UTC(+s.slice(0, 4), +s.slice(5, 7) - 1, +s.slice(8, 10)) / 864e5;
function schritt(x) { const p = Math.pow(10, Math.floor(Math.log10(x || 1))), f = x / p; return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10) * p; }

// Beschriftungen [y, …] der Höhe nach ordnen und auf mindestens d Abstand schieben; die unterste bleibt über max
export function abstandHalten(l, d, max) {
  l.sort((a, b) => a[0] - b[0]);
  for (let i = 1; i < l.length; i++) l[i][0] = Math.max(l[i][0], l[i - 1][0] + d);
  for (let i = l.length - 1, grenze = max; i >= 0; i--, grenze -= d) l[i][0] = Math.min(l[i][0], grenze);
  return l;
}
// Flächen zwischen zwei Reihen, getrennt an jedem Schnittpunkt: [{ plus, punkte: [[i, wert], …] }], plus: a liegt über b
export function flaechen(a, b) {
  const aus = []; let oben = [], unten = [], plus = null;
  const zu = () => { if (oben.length > 1) aus.push({ plus, punkte: [...oben, ...unten.reverse()] }); oben = []; unten = []; plus = null; };
  for (let i = 0; i < a.length; i++) {
    if (a[i] == null || b[i] == null) { zu(); continue; }
    const diff = a[i] - b[i];
    if (plus != null && diff && (diff > 0) !== plus) {   // Schnittpunkt zwischen i-1 und i
      const [j, va] = oben[oben.length - 1], vb = unten[unten.length - 1][1], t = (va - vb) / ((va - vb) - diff), x = j + t * (i - j), v = va + t * (a[i] - va);
      oben.push([x, v]); unten.push([x, v]); zu(); oben.push([x, v]); unten.push([x, v]);
    }
    if (plus == null && diff) plus = diff > 0;
    oben.push([i, a[i]]); unten.push([i, b[i]]);
  }
  zu();
  return aus.filter(f => f.plus != null);
}

// Liniendiagramm mit Fadenkreuz (Maus, Pfeile, Bild auf/ab, Pos1/Ende).
// o = {x:[iso], reihen:[{name, werte, farbe, ende, breite}], fmt, achse (Klasse der Achsenbeschriftung), hoehe, rechts, null, marken:[{i, form: auf, ab, hier (Punkt auf der Linie), sonst Punkt auf der Achse}], tip(i),
//   flaeche:{oben, unten, name} (Nummern zweier Reihen: Fläche dazwischen, blau wo oben über unten liegt, sonst rot; name an ihrem Ende)}
export function linien(box, o) {
  const W = Math.max(260, box.clientWidth || 600), H = o.hoehe || 260, eng = W < 500;
  const namen = [...o.reihen.map(r => r.ende), !eng && o.flaeche && o.flaeche.name].filter(Boolean), breit = Math.max(0, ...namen.map(x => x.length * 7.4 + 14));   // Platz für die längste Beschriftung am Linienende
  const schmal = eng && breit > W * .22;                      // kurze Namen („Papier“, „Index“) stehen auch am Handy neben dem Bild
  const m = { l: eng ? 44 : 58, r: o.rechts ?? (schmal ? 8 : eng ? breit : Math.max(72, breit)), t: 10, b: 26 }, n = o.x.length;
  let lo = Infinity, hi = -Infinity;
  for (const s of o.reihen) for (const v of s.werte) if (v != null) { if (v < lo) lo = v; if (v > hi) hi = v; }
  if (!isFinite(lo)) { lo = 0; hi = 1; }
  if (o.null) lo = Math.min(0, lo);
  const st = schritt((hi - lo) / (H < 200 ? 3 : 4) || 1), y0 = Math.floor(lo / st) * st, y1 = Math.ceil(hi / st) * st || st;
  const X = i => m.l + (n <= 1 ? 0 : i / (n - 1)) * (W - m.l - m.r), Y = v => m.t + (1 - (v - y0) / ((y1 - y0) || 1)) * (H - m.t - m.b);
  const g = svg('svg', { viewBox: `0 0 ${W} ${H}`, height: H, 'aria-hidden': 'true' });
  for (let v = y0; v <= y1 + st / 2; v += st) {
    g.append(svg('line', { class: v === y0 ? 'achse' : 'gitter', x1: m.l, x2: W - m.r, y1: Y(v), y2: Y(v) }),
      svg('text', { x: m.l - 8, y: Y(v) + 4, 'text-anchor': 'end', class: o.achse }, o.fmt(v)));
  }
  const jahre = n > 1 ? (ord(o.x[n - 1]) - ord(o.x[0])) / 365 : 0;
  let letzt = -99;
  for (let i = 1; i < n; i++) {
    const a = o.x[i - 1], b = o.x[i]; let lab = null;
    if (jahre > 2.2) { if (a.slice(0, 4) !== b.slice(0, 4)) { const y = +b.slice(0, 4); if (!eng || jahre < 6 || y % 2 === 0) lab = b.slice(0, 4); } }
    else if (a.slice(5, 7) !== b.slice(5, 7) && (jahre > 1 ? +b.slice(5, 7) % 3 === 1 : true)) lab = MONAT()[+b.slice(5, 7) - 1] + (b.slice(5, 7) === '01' || jahre <= 1 ? ' ' + b.slice(2, 4) : '');
    if (lab && X(i) - letzt > 34) {
      g.append(svg('line', { class: 'achse', x1: X(i), x2: X(i), y1: H - m.b, y2: H - m.b + 4 }), svg('text', { x: X(i), y: H - 8, 'text-anchor': 'middle' }, lab));
      letzt = X(i);
    }
  }
  const k = Math.max(1, Math.floor(n / (W * 1.2))), endY = [];
  if (o.flaeche) {
    const a = o.reihen[o.flaeche.oben].werte, b = o.reihen[o.flaeche.unten].werte;
    for (const f of flaechen(a, b)) g.append(svg('path', { class: f.plus ? 'fl-plus' : 'fl-minus', d: 'M' + f.punkte.map(([i, v]) => X(i).toFixed(1) + ' ' + Y(v).toFixed(1)).join('L') + 'Z' }));
    if (o.flaeche.name && !eng && a[n - 1] != null && b[n - 1] != null) endY.push([(Y(a[n - 1]) + Y(b[n - 1])) / 2, o.flaeche.name, X(n - 1)]);
  }
  for (const r of o.reihen) {
    let d = '', last = null;
    for (let i = 0; i < n; i += (i + k < n ? k : Math.max(1, n - 1 - i))) {
      const v = r.werte[i]; if (v == null) continue;
      d += (d ? 'L' : 'M') + X(i).toFixed(1) + ' ' + Y(v).toFixed(1); last = i; if (i === n - 1) break;
    }
    if (r.werte[n - 1] != null && last !== n - 1) { d += 'L' + X(n - 1).toFixed(1) + ' ' + Y(r.werte[n - 1]).toFixed(1); last = n - 1; }
    if (!d) continue;
    g.append(svg('path', { class: 'ln-' + r.farbe, d, 'stroke-width': r.breite || 2 }));
    if (r.ende && last != null) endY.push([Y(r.werte[last]), r.ende, X(last)]);
  }
  abstandHalten(endY, 16, H - m.b);
  // schmal: rechts ist kein Platz, der Name steht am Ende seiner Linie im Bild, der obere darüber, der untere darunter
  endY.sort((a, b) => a[0] - b[0]).forEach(([y, t, x], i) => g.append(schmal ? svg('text', { class: 'ende', x, y: i ? Math.min(y + 16, H - m.b - 4) : Math.max(y - 8, m.t + 8), 'text-anchor': 'end' }, t)
    : svg('text', { class: 'ende', x: x + 8, y: y + 4 }, t)));
  for (const mk of o.marken || []) {
    const v = o.reihen[0].werte[mk.i]; if (v == null) continue; const x = X(mk.i), y = Y(v);
    if (mk.form === 'auf') g.append(svg('path', { class: 'marke-auf', d: `M${x} ${y + 5}l-5 9h10z` }));
    else if (mk.form === 'ab') g.append(svg('path', { class: 'marke-ab', d: `M${x} ${y - 5}l-5 -9h10z` }));
    else if (mk.form === 'hier') g.append(svg('circle', { class: 'marke-hier', cx: x, cy: y, r: 5 }));
    else g.append(svg('circle', { class: 'marke-punkt', cx: x, cy: Y(y0) - 5, r: 3 }));
  }
  const da = o.titel ? o.reihen[0].werte.flatMap((v, i) => v == null ? [] : [i]) : [];
  if (da.length) box.setAttribute('aria-label', T.bild.linien(o.titel, datum(o.x[da[0]]), datum(o.x[da[da.length - 1]]), ...(VERBORGEN.an ? [] : [da[0], da[da.length - 1]].map(i => o.wert(o.reihen[0].werte[i])))));
  const kreuz = svg('line', { class: 'kreuz', y1: m.t, y2: H - m.b });
  const punkte = o.reihen.map(r => svg('circle', { class: 'pt-' + r.farbe, r: 4 }));
  const hov = svg('g', { visibility: 'hidden' }, kreuz, punkte);
  g.append(hov, svg('rect', { x: m.l, y: 0, width: Math.max(0, W - m.l - m.r), height: H, fill: 'transparent' }));
  ersetze(box, g);
  let akt = n - 1;
  function zeige(i, cx, cy) {
    akt = i; hov.setAttribute('visibility', 'visible');
    const x = X(i); kreuz.setAttribute('x1', x); kreuz.setAttribute('x2', x);
    punkte.forEach((c, j) => { const v = o.reihen[j].werte[i]; c.setAttribute('cx', x); c.setAttribute('cy', v == null ? -99 : Y(v)); });
    const rb = g.getBoundingClientRect();
    ttZeigen(cx ?? rb.left + x * rb.width / W, cy ?? rb.top + 20, o.tip(i));
  }
  g.addEventListener('pointermove', e => {
    const rb = g.getBoundingClientRect(), x = (e.clientX - rb.left) * W / rb.width;
    zeige(Math.max(0, Math.min(n - 1, Math.round((x - m.l) / (W - m.l - m.r) * (n - 1)))), e.clientX, e.clientY);
  });
  const weg = () => { hov.setAttribute('visibility', 'hidden'); ttWeg(); };
  g.addEventListener('pointerleave', weg);
  box.onkeydown = e => {
    const sch = { ArrowLeft: -5, ArrowRight: 5, PageUp: -21, PageDown: 21 }[e.key];
    if (sch) { e.preventDefault(); zeige(Math.max(0, Math.min(n - 1, akt + sch * (e.shiftKey ? 4 : 1)))); }
    else if (e.key === 'Home' || e.key === 'End') { e.preventDefault(); zeige(e.key === 'Home' ? 0 : n - 1); }
    else if (e.key === 'Escape') { e.stopPropagation(); weg(); }
  };
  box.onblur = weg;
}

let muster = 0;
// Gestapelte Säulen. o = {kat, stapel:[{name, farbe, werte, muster (schraffiert statt farbig)}], fmt, hoehe, titel, tip(i), oben(i) (Text über der Säule, wo sie breit genug ist)}
export function saeulen(box, o) {
  const W = Math.max(260, box.clientWidth || 600), rand = Math.max(...o.stapel.map(s => s.name.length)) * 7.4 + 14, benannt = rand < W * .2;   // Platz für die Namen neben der letzten Säule
  const H = o.hoehe || 200, m = { l: W < 500 ? 44 : 58, r: benannt ? rand : 8, t: 10, b: 24 }, n = o.kat.length;
  let hi = 0;
  for (let i = 0; i < n; i++) { let s = 0; for (const st of o.stapel) s += Math.max(0, st.werte[i]); hi = Math.max(hi, s); }
  const st = schritt(hi / 3 || 1), y1 = Math.ceil(hi / st) * st || st, bw = (W - m.l - m.r) / n, w = o.zahl ? Math.min(52, bw * .8) : Math.min(36, bw * .62);
  const Y = v => m.t + (1 - v / y1) * (H - m.t - m.b);
  const g = svg('svg', { viewBox: `0 0 ${W} ${H}`, height: H, 'aria-hidden': 'true' });
  for (let v = 0; v <= y1 + st / 2; v += st) g.append(svg('line', { class: v === 0 ? 'achse' : 'gitter', x1: m.l, x2: W - m.r, y1: Y(v), y2: Y(v) }), svg('text', { x: m.l - 8, y: Y(v) + 4, 'text-anchor': 'end' }, o.fmt(v)));
  const mid = 'muster-' + (++muster), art = s => s.muster ? { class: 'f-muster', fill: `url(#${mid})` } : { class: 'f-' + s.farbe };
  if (o.stapel.some(s => s.muster)) g.append(svg('defs', null, svg('pattern', { id: mid, width: 5, height: 5, patternUnits: 'userSpaceOnUse', patternTransform: 'rotate(45)' },
    svg('rect', { class: 'muster-grund', width: 5, height: 5 }), svg('line', { class: 'muster-strich', x1: 0, y1: 0, x2: 0, y2: 5 }))));
  const ziele = []; let akt = n;
  // was die Farben heißen, steht neben der letzten Säule, wie der Name am Ende einer Linie
  if (benannt) {
    let unten = 0;
    const namen = o.stapel.flatMap(s => { const v = Math.max(0, s.werte[n - 1]), y = (Y(unten) + Y(unten + v)) / 2; unten += v; return [[y, s.name]]; });
    abstandHalten(namen, 16, H - m.b);
    for (const [y, t] of namen) g.append(svg('text', { class: 'ende', x: W - m.r + 6 - (bw - w) / 2, y: y + 4 }, t));
  }
  for (let i = 0; i < n; i++) {
    const x = m.l + bw * i + (bw - w) / 2; let basis = 0;
    o.stapel.forEach((s, j) => {
      const v = Math.max(0, s.werte[i]); if (v <= 0) return;
      const yb = Y(basis), y = Y(basis + v);
      const h = Math.max(0, yb - y - (j ? 2 : 0));
      g.append(svg('rect', { ...art(s), x, y, width: w, height: h }));
      basis += v;
    });
    // die Zahl des untersten Teils steht in ihm, oben; ist er dafür zu klein, nennen sie Zeiger und Tabelle
    const text = o.zahl && o.zahl(i), v0 = Math.max(0, o.stapel[0].werte[i]);
    if (text && w >= text.length * 7 && Y(0) - Y(v0) >= 20) g.append(svg('text', { class: 'saeule-zahl', x: x + w / 2, y: Y(v0) + 15, 'text-anchor': 'middle' }, text));
    if (bw > 26 || i % 2 === 0) g.append(svg('text', { x: x + w / 2, y: H - 6, 'text-anchor': 'middle' }, o.kat[i]));
    const ziel = svg('rect', { class: 'ziel', x: m.l + bw * i, y: m.t, width: bw, height: H - m.t - m.b, fill: 'transparent' });
    ziel.addEventListener('pointermove', e => { akt = i; ttZeigen(e.clientX, e.clientY, o.tip(i)); });
    ziel.addEventListener('pointerleave', ttWeg);
    ziele.push(ziel); g.append(ziel);
  }
  ersetze(box, g);
  // Tastatur wie bei den Linien: Pfeile von Säule zu Säule, Pos1/Ende, Esc
  box.tabIndex = 0; box.setAttribute('role', 'img'); box.setAttribute('aria-label', T.bild.saeulen(o.titel || ''));
  const zeige = i => { akt = i; ziele.forEach((z, j) => z.classList.toggle('an', j === i)); const r = ziele[i].getBoundingClientRect(); ttZeigen(r.left + r.width / 2, r.top + 20, o.tip(i)); };
  const weg = () => { ziele.forEach(z => z.classList.remove('an')); ttWeg(); };
  box.onkeydown = e => {
    const ziel = { ArrowLeft: Math.max(0, akt - 1), ArrowRight: Math.min(n - 1, akt + 1), Home: 0, End: n - 1 }[e.key];
    if (ziel != null) { e.preventDefault(); zeige(ziel); } else if (e.key === 'Escape') { e.stopPropagation(); weg(); }
  };
  box.onblur = weg;
}

// Waagerechte Balken (HTML), wahlweise um eine Nulllinie. zeilen: [{name (Node|Text), wert, inhalt (Node)}]; neutral: grau, für Anteile
export function balken(box, zeilen, { divergent = false, neutral = false, leerText } = {}) {
  if (!zeilen.length) { ersetze(box, leereAnsicht('klein', { satz: leerText })); return; }
  const maxP = Math.max(0, ...zeilen.map(z => z.wert)), maxN = divergent ? Math.max(0, ...zeilen.map(z => -z.wert)) : 0;
  const sp = maxP + maxN || 1, nullX = maxN / sp * 100;
  ersetze(box, zeilen.map(z => {
    const breite = Math.abs(z.wert) / sp * 100, links = z.wert >= 0 ? nullX : nullX - breite;
    const titel = typeof z.name === 'string' ? z.name : z.name.textContent;
    return [el('span', { class: 'name', title: titel }, z.name), el('span', { class: 'wert' }, z.inhalt),
      el('span', { class: 'spur' }, divergent ? el('span', { class: 'null', stil: { left: nullX + '%' } }) : null,
        el('i', { class: neutral ? 'b-neutral' : z.wert >= 0 ? 'b-s1' : 'b-neg', stil: { left: links + '%', width: breite + '%' } }))];
  }));
}
