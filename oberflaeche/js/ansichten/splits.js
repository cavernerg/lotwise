// Splits aus dem Kurslauf gesammelt prüfen und buchen (GET/POST /api/pruefliste/splits). Je Split eine Zeile: Papier,
// Tag, Verhältnis in Worten, Bankbestand vorher und nachher. Vorausgewählt sind nur passende (vorher stimmt der Bestand,
// danach weicht die Bank genau im Verhältnis ab) und solche, die erst nach dem vorigen Split desselben Papiers passen (passt_nach;
// abgewählt, wenn der vorige abgewählt wird); nicht passende stehen getrennt mit Grund und dem Satz, was zu tun ist, und lassen sich
// hier nicht buchen. Passt keiner, steht das oben und statt „Eintragen“ führt ein Knopf zum nächsten Schritt (danach: {text, oeffnen}).
// Abbruch am Proxy wie bei den Papieren: nachsehen, was schon gebucht ist, mit dem Rest weiter, höchstens drei Versuche.
import { el, ersetze } from '../dom.js';
import { api } from '../api.js';
import { datum, stk } from '../format.js';
import { T } from '../texte.js';
import { fussNachSchritt, knopf, leereAnsicht, marke } from '../ui/bausteine.js';
import { alleHaken, auswahlStand, sammelFenster, schliessenFragen } from '../ui/sammel.js';
import { fehlerBand, ladeFehler } from '../ui/felder.js';
import { fehlerText, toast } from '../ui/meldung.js';
import { erkl } from '../ui/erklaerung.js';
import { neuLaden } from './aktionen.js';
import { paketSenden } from './paket.js';
import { nachlauf, neuGefragt } from './pruefung.js';

const PAKET = 25;

// „4:1“ → aus 1 Stück werden 4; „1:10“ → aus 10 Stück wird 1
export function verhaeltnisText(v) {
  const [z, n] = String(v || '').split(':').map(Number);
  return z && n ? T.splits.inWorten(z, n) : String(v || '–');
}
// Grund, warum ein Split nicht passt (Schlüssel in T.splits.wasTun und T.splits.warum)
export const grundVon = s => !s.nachher ? 'ohneBericht' : s.vorher && s.vorher.status !== 'ok' ? 'vorherFalsch' : 'nichtImVerhaeltnis';
export const passt = s => !!(s.passt || s.passt_nach);
// der Grund steht einmal über allen: fehlt überall nur der Depotauszug, ist es dieser, sonst der häufigste
const warum = zs => zs.every(z => grundVon(z.s) === 'ohneBericht') ? T.splits.warum.ohneBericht : T.splits.warum.sonst;
// Stück laut Bank; in der Zeile eines Splits, der nicht passt, ist nur die abweichende Zahl markiert
const bestand = (b, falsch = null) => b ? el('span', null, falsch ? el('mark', null, stk(b.bank)) : stk(b.bank), el('span', { class: 'sub' }, T.splits.am(datum(b.stichtag)), falsch ? ', ' + falsch : '')) : falsch ? el('mark', null, T.splits.ohneAuszug) : '–';

// so viele Stück müsste die Bank nach dem Split zeigen
const erwartet = s => { const [z, n] = s.verhaeltnis.split(':').map(Number); return s.nachher.app * z / n; };

// Stück, die zwischen den beiden Auszügen gekauft oder verkauft wurden: Darum ist nicht einfach das Vielfache von vorher erwartet
const dazu = s => s.vorher && s.nachher ? s.nachher.app - s.vorher.app : 0;

export async function splitsDialog(danach) {
  const status = el('p', { class: 'muted klein', role: 'status', 'aria-live': 'polite' }, T.allg.laedt);
  const koerper = el('tbody');
  const band = el('div', { class: 'band-platz' });
  const knopfA = knopf(T.splits.buchen(0), { disabled: true, 'data-schreibt': '' }, 'haupt');
  const knopfZ = knopf(T.akt.abbrechen, { onclick: () => schliessen() }, 'leise');
  const zahl = el('span', { class: 'sammel-zahl' });
  const geht = passt;
  let laeuft = false, halt = false, schliessenNach = false, zeilen = [];
  // ein Split, der erst nach dem vorigen passt, geht mit ihm (kette)
  const alle = alleHaken(() => zeilen.filter(z => geht(z.s) && !z.fertig).map(z => z.haken), an => { for (const z of zeilen) if (geht(z.s) && !z.fertig) z.haken.checked = an; kette(); zaehle(); }, () => zeilen.filter(z => !z.fertig).length);
  const { dlg, form } = sammelFenster({ titel: T.splits.titel, text: T.splits.text, stand: status, alle: alle.knoten, zahl, knoepfe: [knopfZ, knopfA], inhalt: [
    el('div', { class: 'tab-scroll' }, el('table', { class: 't papiere splits' }, el('thead', null, el('tr', null,
      el('th', { class: 'wahl' }, T.splits.sp.buchen), ['papier', 'tag', 'verhaeltnis', 'vorher', 'nachher'].map(s => el('th', { class: ['vorher', 'nachher'].includes(s) ? 'n' : '' }, T.splits.sp[s])))),
      koerper)), band] });
  const schliessen = schliessenFragen(dlg, band, T.splits.schliessenFrage, () => laeuft, () => { halt = true; schliessenNach = true; });

  let liste;
  try { liste = (await api('/api/pruefliste/splits')).splits; }
  catch (e) { ersetze(band, ladeFehler(T.laden.fragen, e, () => { dlg.close('wechsel'); splitsDialog(danach); })); return; }
  zeilen = liste.map(s => ({ s, haken: el('input', { type: 'checkbox', checked: geht(s), disabled: !geht(s), 'aria-label': T.splits.waehle(s.name || s.isin) }), zustand: el('span', { class: 'zustand' }) }));
  // passt erst nach dem vorigen: ohne den vorigen nicht wählbar (auch über mehrere Glieder)
  const nach = z => zeilen.find(x => x.s.id === z.s.passt_nach);
  const kette = () => { for (const z of zeilen) if (z.s.passt_nach && !z.fertig) { const v = nach(z), an = !!v && (v.haken.checked || v.fertig);
    if (!an) z.haken.checked = false; z.haken.disabled = !an; } };
  const zeileEl = z => { const g = geht(z.s) ? null : grundVon(z.s), P = T.splits.sp; return el('tr', { class: g ? 'unvollstaendig' : '' }, el('td', { class: 'wahl' }, z.haken),
    el('td', { class: 'p-name' }, z.s.name || z.s.isin, el('span', { class: 'sub' }, z.s.isin), z.s.passt_nach ? el('span', { class: 'sub' }, T.splits.passtNach) : null, z.zustand),
    el('td', { class: 'nw', 'data-sp': P.tag }, datum(z.s.datum)), el('td', { 'data-sp': P.verhaeltnis }, verhaeltnisText(z.s.verhaeltnis)),
    el('td', { class: 'n', 'data-sp': P.vorher }, bestand(z.s.vorher, g === 'vorherFalsch' && T.splits.inLotwise(stk(z.s.vorher.app)))), el('td', { class: 'n', 'data-sp': P.nachher }, bestand(z.s.nachher, !!g && g !== 'vorherFalsch' && T.splits.erwartet(z.s.nachher ? stk(erwartet(z.s)) : '', dazu(z.s), stk(Math.abs(dazu(z.s))))))); };
  const passend = zeilen.filter(z => geht(z.s)), andere = zeilen.filter(z => !geht(z.s));
  ersetze(koerper, passend.map(zeileEl),
    andere.length ? [el('tr', { class: 'abschnitt' }, el('td', { colspan: '6' }, el('b', null, T.splits.andereTitel(andere.length)), ' ', el('span', null, warum(andere)), ' ', erkl(T.fragen.mehrDazu, T.splits.wasDann))),
      ...andere.map(zeileEl)] : null);
  const zaehle = () => { const n = zeilen.filter(z => z.haken.checked && !z.fertig).length; auswahlStand(zahl, knopfA, n, laeuft); alle.stand(); knopfA.textContent = weiter ? T.papiere.weiter : T.splits.buchen(n); };
  let weiter = false;
  for (const z of zeilen) z.haken.addEventListener('change', () => { kette(); zaehle(); });
  status.textContent = '';
  alle.knoten.hidden = !passend.length;
  if (!passend.length) {                                                // nichts zu buchen: sagen und weiterführen
    ersetze(band, leereAnsicht('klein', { satz: T.splits.nichts }));
    ersetze(form.querySelector('.fuss'), knopf(T.splits.schliessen, { onclick: () => dlg.close('ab') }, 'leise'),
      danach ? knopf(danach.text, { 'data-schreibt': '', onclick: () => { dlg.close('ab'); danach.oeffnen(); } }, 'haupt') : null);
    return;
  }
  zaehle();

  const markiere = (z, ok, text) => {
    if (ok) { z.fertig = true; z.haken.checked = false; z.haken.disabled = true; ersetze(z.zustand, marke('ok', T.splits.gebucht)); }
    else ersetze(z.zustand, marke('fe', T.papiere.fehler), ' ', el('span', { class: 'klein' }, text || ''));
  };
  knopfA.onclick = async () => {
    const auswahl = zeilen.filter(z => z.haken.checked && !z.fertig);
    laeuft = true; halt = false; weiter = false; zaehle(); ersetze(band);
    let ok = 0, fehler = 0, abbruch = null;
    for (let i = 0; i < auswahl.length && !halt && !abbruch; i += PAKET) {
      status.textContent = T.splits.fortschritt(ok, auswahl.length);
      const r = await paketSenden(auswahl.slice(i, i + PAKET), {
        senden: async teil => {
          for (const e of (await api('/api/pruefliste/splits', { daten: { ids: teil.map(z => z.s.id) } })).ergebnisse) { const z = teil.find(x => x.s.id === e.id); if (!z) continue;
            if (e.ok || e.schon) { ok++; markiere(z, true); } else { fehler++; markiere(z, false, e.fehler && e.fehler.text); } }
        },
        offene: async () => new Set((await api('/api/pruefliste/splits')).splits.map(s => s.id)), id: z => z.s.id, erledigt: z => { ok++; markiere(z, true); },
        nochmal: v => { status.textContent = T.papiere.nochmal(v); }, angehalten: () => halt });
      if (r) abbruch = r.stumm ? T.splits.unterbrochen(ok, auswahl.length) : fehlerText(r.fehler);
    }
    laeuft = false;
    if (abbruch) { weiter = true; ersetze(band, fehlerBand(abbruch)); }
    status.textContent = abbruch ? T.splits.unterbrochen(ok, auswahl.length) : T.papiere.bilanz(T.splits.ergebnis(ok), fehler);
    zaehle();
    fussNachSchritt(knopfZ, knopfA, { erledigt: zeilen.some(z => z.fertig), waehlbar: zeilen.some(z => !z.fertig && !z.haken.disabled), zu: () => dlg.close('ab'), dlg, danach: neuGefragt });
    if (ok) { await neuLaden(); nachlauf(); }
    if (schliessenNach) { dlg.close('ab'); if (ok) toast(T.splits.fertig(ok)); return; }
    if (ok && !fehler && !abbruch && !zeilen.some(z => !z.fertig && z.haken.checked)) { dlg.close('ok'); toast(T.splits.fertig(ok)); }
  };
}
