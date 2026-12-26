// Zahleneingabe in Masken: 1.080,00 · 1080,00 · 1080.00 sind gleich; ein einzelnes Trennzeichen mit genau drei Ziffern
// danach (1.080) ist mehrdeutig und wird zurückgefragt, nie still gelesen. Mehr Nachkommastellen als erlaubt: Fehler.
const STELLEN = { betrag: 2, stueck: 6, kurs: 10 };
const LEER = /[\s   ']/g;

// art: betrag | stueck | kurs. Ergebnis {ok, wert} | {ok:false, leer} | {ok:false, fehler:'form'|'stellen'} | {ok:false, mehrdeutig:[a, b]}
export function leseZahl(text, art = 'betrag') {
  let s = String(text ?? '').replace(/€/g, '').trim().replace(/−/g, '-');
  if (!s) return { ok: false, leer: true };
  let vz = '';
  if (s[0] === '-' || s[0] === '+') { vz = s[0] === '-' ? '-' : ''; s = s.slice(1).trim(); }
  if (!/^[0-9.,\s   ']+$/.test(s) || !/[0-9]/.test(s)) return { ok: false, fehler: 'form' };
  const punkte = (s.match(/\./g) || []).length, kommas = (s.match(/,/g) || []).length;
  let dez = null;   // Dezimaltrennzeichen
  if (punkte && kommas) dez = s.lastIndexOf('.') > s.lastIndexOf(',') ? '.' : ',';
  else if (punkte === 1) dez = '.';
  else if (kommas === 1) dez = ',';
  const tausend = dez === '.' ? ',' : dez === ',' ? '.' : punkte ? '.' : kommas ? ',' : null;
  if (dez && (s.split(dez).length - 1) !== 1) return { ok: false, fehler: 'form' };
  const [ganz, bruch = ''] = dez ? s.split(dez) : [s];
  if (!/^[0-9]*$/.test(bruch) || (dez && !bruch)) return { ok: false, fehler: 'form' };
  const gruppen = ganz.replace(LEER, ' ').split(new RegExp('[ ' + (tausend ? '\\' + tausend : '') + ']'));
  if (gruppen.length > 1 ? !(/^[0-9]{1,3}$/.test(gruppen[0]) && gruppen.slice(1).every(g => /^[0-9]{3}$/.test(g))) : !/^[0-9]*$/.test(ganz))
    return { ok: false, fehler: 'form' };
  if (!ganz && !bruch) return { ok: false, fehler: 'form' };
  const ziffern = gruppen.join('') || '0';
  const stellen = bruch.replace(/0+$/, '').length;
  const zuViel = stellen > STELLEN[art];
  // 1.080 oder 1,080: Tausender oder Dezimal? Nur eindeutig, wenn keine andere Gruppe und die Ganzzahl mit 0 beginnt.
  if (dez && !(punkte && kommas) && bruch.length === 3 && gruppen.length === 1 && /^[1-9][0-9]{0,2}$/.test(ganz)) {
    if (zuViel) return { ok: false, fehler: 'stellen' };
    return { ok: false, mehrdeutig: [Number(vz + ziffern + '.' + bruch), Number(vz + ziffern + bruch)] };
  }
  if (zuViel) return { ok: false, fehler: 'stellen' };
  return { ok: true, wert: Number(vz + ziffern + (bruch ? '.' + bruch : '')) };
}

// Eine Zelle einer CSV-Datei, wie im Server (lotwise/ausgabe/export_pp.py): Was eine Tabelle als Formel läse, bekommt ein Hochkomma; Zahlen bleiben Zahlen
export const csvZelle = v => { const s = String(v ?? ''); return /^'?[=+\-@\t\r]/.test(s) && !/^[+-]?\d+([.,]\d+)?$/.test(s) ? "'" + s : s; };
