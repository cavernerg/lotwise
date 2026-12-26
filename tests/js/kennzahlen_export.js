// Zahlen der Oberfläche als JSON, gerechnet mit den Modulen, die auch der Browser lädt. Für tests/test_kennzahlen_gleich.py.
//   node tests/js/kennzahlen_export.js <datei.json>     {"depot": <GET /api/depot>, "faelle": [Fall]} -> [Ergebnis] auf stdout
// Fall: {depot, isin, von, bis}, immer nach Steuern und mit Erträgen; der Ablauf ist der von app.js (stand()).
import fs from 'node:fs';
import { DepotEngine } from '../../oberflaeche/js/engine.js';
import { berechne, gruppe, jahresRenditen, kopfzahlen, kurseErgaenzen, offeneRechnen, ohnePapier, offenerWert, verlaufGesamt } from '../../oberflaeche/js/rechnen.js';

const { depot, faelle } = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const D = kurseErgaenzen(depot), E = DepotEngine(D);
const summe = g => ({ wert: g.wert, einsatz: g.einsatz, gewinn: g.gewinn, rendite: g.rendite });

const aus = faelle.map(f => {
  const ZR = E.zeitraum(f.von || f.bis ? 'frei' : 'seit', { von: f.von, bis: f.bis });
  const opt = { von: ZR.von, bis: ZR.bis, steuer: true, div: true }, passt = r => (!f.depot || r.t.depot === f.depot) && (!f.isin || r.t.isin === f.isin);
  const b = berechne(E, D, opt), rs = b.rs.filter(passt), os = offeneRechnen(E, b.offen, opt).filter(passt);
  const ts = rs.map(r => r.t), k = kopfzahlen(E, ts, ZR, null, f.isin ? [] : ohnePapier(D, ZR, f.depot ? [f.depot] : null)), v = verlaufGesamt(E, ts, os.map(r => r.t), { bis: ZR.bis }), jahre = jahresRenditen(E, ts, ZR, D.stand).jahre;
  return { summe: summe(gruppe(E, rs)), kopf: { wert: k.wert, gewinn: k.gewinn, anfang: k.anfang, ertraege: k.teile.ertraege, depotwert: k.wert + offenerWert(os) },
    offen: os.map(r => ({ id: r.t.id, wert: r.wert, end_stk: r.endStk })),
    jahre: jahre.map(j => j.rendite),
    tranchen: rs.map(r => ({ id: r.t.id, ...summe(E.gruppe([r])), start: r.start, ende: r.ende, end_stk: r.endStk })),
    verlauf: v && { ab: D.tage[v.i0], wert: Array.from(v.wert) } };
});
fs.writeFileSync(1, JSON.stringify(aus));
