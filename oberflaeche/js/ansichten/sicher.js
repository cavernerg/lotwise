// Sichere Vorschläge gesammelt prüfen und übernehmen (GET/POST /api/pruefliste/sicher): Fragen mit genau einem Ein-Klick-
// Vorschlag, in der Reihenfolge, in der der Server sie bucht. Je Zeile ein Satz, was gebucht wird, der Beleg per Klick;
// gruppiert nach Art (gleichartige überfliegen), alle vorausgewählt. Gesendet in Paketen; was der Server in seiner Zeit nicht
// schafft („offen“), geht gefahrlos noch einmal. Abbruch am Proxy: nachsehen, was nicht mehr offen ist, Rest erneut (höchstens
// drei Versuche). Am Ende: gebucht, durch Früheres erledigt, braucht jetzt eine Entscheidung (mit Link), Fehler; dazu was gebucht
// wurde, je Zeile mit dem Papier verlinkt.
import { el, ersetze } from '../dom.js';
import { api } from '../api.js';
import { DEPOTS, depotName, papier } from '../daten.js';
import { datum, eur, stk } from '../format.js';
import { adresse, seitenLink } from '../zustand.js';
import { T } from '../texte.js';
import { fussNachSchritt, knopf, marke } from '../ui/bausteine.js';
import { alleHaken, auswahlStand, hakenStand, sammelFenster, schliessenFragen } from '../ui/sammel.js';
import { belegWeg } from '../ui/beleg.js';
import { fehlerBand, ladeFehler } from '../ui/felder.js';
import { fehlerText, toast } from '../ui/meldung.js';
import { neuLaden } from './aktionen.js';
import { verhaeltnisText } from './splits.js';
import { paketSenden } from './paket.js';
import { nachlauf, neuGefragt } from './pruefung.js';

const PAKET = 50;

// „Dividende 12,00 € für Musterpapier AG am 03.05.2024“, „Split für Musterpapier AG am 03.05.2024: aus 1 Stück werden 2“; ohne Stück und
// Betrag (Kennung) der Titel des Servers
const ISIN = /\b[A-Z]{2}[A-Z0-9]{9}\d\b/g;
export function satz(f) {
  const name = f.isin ? papier(f.isin).name : null;
  const titel = String(f.titel || '').replace(ISIN, i => papier(i).name);        // Kennungen im Titel als Name des Papiers
  if (f.art === 'split' && f.verhaeltnis) return [T.art.split, name ? T.sicher.fuer(name) : null, f.datum ? T.sicher.am(datum(f.datum)) : null].filter(Boolean).join(' ') + ': ' + verhaeltnisText(f.verhaeltnis);
  if (f.stueck == null && f.betrag == null) return [titel, name && !titel.includes(name) ? T.sicher.fuer(name) : null].filter(Boolean).join(' ');
  return [T.art[f.art] || f.art, f.stueck != null ? T.papier.stk(stk(Number(f.stueck))) : null, f.betrag != null ? eur(Number(f.betrag)) : null,
    name ? T.sicher.fuer(name) : null, f.datum ? T.sicher.am(datum(f.datum)) : null].filter(Boolean).join(' ');
}
// Wortgleiche Zeilen: der Beleg, aus dem sie stammen, unterscheidet sie. Ob der Vorgang zweimal vorkam oder doppelt gefunden wurde, weiß
// nur der Nutzer: Ab der zweiten ist keine vorab angehakt, „Alle auswählen“ lässt sie aus, und der Grund steht darunter. Dasselbe gilt für
// einen geschätzten Kaufpreis: Die Bank nennt ihn nicht
function unterschiede(fragen) {
  const gleich = new Map();
  for (const f of fragen) { const k = `${satz(f)}|${f.depot}`; gleich.set(k, [...(gleich.get(k) || []), f]); }
  const zusatz = new Map(), doppelt = new Set(), datei = f => ((f.dokumente || [])[0] || {}).dateiname;
  // der erste Weg, der jede Zeile eindeutig nennt: Dateiname, dann Dateiname mit Belegnummer, zuletzt nur die Belegnummer. Gibt es
  // keinen, bleiben die Zeilen gleich: „Frage öffnen“ und der Satz darunter helfen weiter, eine interne Nummer nicht
  const wege = [f => datei(f) && T.sicher.aus(datei(f)), f => datei(f) && f.dokument_id && `${T.sicher.aus(datei(f))} (${T.sicher.beleg(f.dokument_id)})`, f => f.dokument_id && T.sicher.beleg(f.dokument_id)];
  for (const l of gleich.values()) if (l.length > 1) {
    const weg = wege.find(w => l.every(w) && new Set(l.map(w)).size === l.length);
    l.forEach((f, i) => { if (i) doppelt.add(f.id); if (weg) zusatz.set(f.id, weg(f)); });
  }
  return { zusatz, doppelt };
}
const artName = f => f.antwort === 'kennung_von' ? T.sicher.kennungen : T.art[f.art] || T.sicher.sonst;

export async function sicherDialog() {
  const status = el('p', { class: 'muted klein', role: 'status', 'aria-live': 'polite' }, T.allg.laedt);
  const liste = el('div', { class: 'sicher-liste' });
  const band = el('div', { class: 'band-platz' });
  const ende = el('div', { class: 'sicher-ende' });
  const zahl = el('span', { class: 'sammel-zahl' });
  const knopfA = knopf(T.sicher.knopf(0), { disabled: true, 'data-schreibt': '' }, 'haupt');
  let laeuft = false, halt = false, schliessenNach = false, zeilen = [];
  const knopfZ = knopf(T.akt.abbrechen, { onclick: () => schliessen() }, 'leise');
  const fussPruefen = () => fussNachSchritt(knopfZ, knopfA, { erledigt: zeilen.some(z => z.fertig), waehlbar: zeilen.some(z => !z.fertig), zu: () => dlg.close('ab'), dlg, danach: neuGefragt });
  const offene = zs => zs.filter(z => !z.fertig && !z.einzeln).map(z => z.haken), setze = zs => an => { for (const h of offene(zs)) h.checked = an; zaehle(); };
  const alle = alleHaken(() => offene(zeilen), an => setze(zeilen)(an));
  const { dlg } = sammelFenster({ titel: T.sicher.titel, text: T.sicher.text, stand: status, alle: alle.knoten, inhalt: [liste, ende, band], zahl, knoepfe: [knopfZ, knopfA] });
  const schliessen = schliessenFragen(dlg, band, T.sicher.schliessenFrage, () => laeuft, () => { halt = true; schliessenNach = true; });

  let fragen;
  try { fragen = (await api('/api/pruefliste/sicher')).fragen; }
  catch (e) { ersetze(band, ladeFehler(T.laden.fragen, e, () => { dlg.close('wechsel'); sicherDialog(); })); return; }
  const { zusatz, doppelt } = unterschiede(fragen), nr = f => (f.dokument_id ?? ((f.dokumente || [])[0] || {}).id) || null, ganz = f => [satz(f), zusatz.get(f.id)].filter(Boolean).join(', ');
  const grund = f => doppelt.has(f.id) ? T.sicher.doppelt : (f.geschaetzt || []).length ? T.sicher.geschaetzt : null;
  zeilen = fragen.map(f => ({ f, einzeln: grund(f), haken: el('input', { type: 'checkbox', checked: !grund(f), 'aria-label': T.sicher.waehle(ganz(f)), 'aria-describedby': grund(f) ? 'einzeln-' + f.id : null }), zustand: el('span', { class: 'zustand' }) }));
  // eine wortgleiche zweite Zeile wählt „Alle auswählen“ nicht mit; solange sie frei bleibt, steht der Haken dazwischen
  const haken = (h, zs) => { const da = zs.filter(z => !z.fertig); hakenStand(h, da.filter(z => z.haken.checked).length, offene(zs).length, da.length); };
  const zaehle = () => {
    const n = zeilen.filter(z => z.haken.checked && !z.fertig).length;
    auswahlStand(zahl, knopfA, n, laeuft); haken(alle.knoten.querySelector('input'), zeilen); knopfA.textContent = T.sicher.knopf(n);
    for (const g of gruppen) { g.zahl.textContent = T.sicher.gewaehlt(g.zs.filter(z => z.haken.checked && !z.fertig).length, g.zs.length); haken(g.alle, g.zs); }
  };
  // Gruppen nach Art in der Reihenfolge des ersten Auftretens (die Buchungsreihenfolge bleibt die des Servers)
  const arten = [...new Set(zeilen.map(z => artName(z.f)))];
  const gruppen = arten.map(a => {
    const zs = zeilen.filter(z => artName(z.f) === a);
    const gruppe = el('input', { type: 'checkbox', checked: true, 'aria-label': T.sicher.gruppeWaehlen(a) });
    gruppe.onchange = () => setze(zs)(gruppe.checked);
    return { a, zs, alle: gruppe, zahl: el('span', { class: 'muted klein' }) };
  });
  for (const z of zeilen) z.haken.addEventListener('change', zaehle);
  ersetze(liste, gruppen.map(g => el('details', { class: 'auf gruppe sicher-gruppe', open: g.zs.length <= 10 ? true : null, 'data-art': g.a },
    el('summary', null, el('label', { class: 'schalter', onclick: e => e.stopPropagation() }, g.alle), el('b', null, g.a, ' '), g.zahl),
    el('ul', { class: 'sicher-zeilen' }, g.zs.map(z => el('li', { 'data-id': String(z.f.id) }, el('label', null, z.haken, el('span', null, satz(z.f), zusatz.has(z.f.id) ? el('span', { class: 'muted sicher-zusatz' }, ', ' + zusatz.get(z.f.id)) : null, z.f.depot && DEPOTS.length > 1 ? el('span', { class: 'muted' }, ', ' + depotName(z.f.depot)) : null)), ' ',
      nr(z.f) ? belegWeg(nr(z.f), { class: 'klein', von: ganz(z.f) }) : null,
      ' ', el('a', { class: 'klein', href: adresse('belege', '', { t: 'pruefen', p: String(z.f.id) }), onclick: () => dlg.close('ab') }, T.sicher.frage), z.zustand,
      z.einzeln ? el('span', { class: 'sub', id: 'einzeln-' + z.f.id }, z.einzeln) : null))))));
  status.textContent = fragen.length ? '' : T.sicher.keine;
  zaehle(); fussPruefen();

  const erg = { gebucht: [], schon: [], geaendert: [], fehler: [] };
  const markiere = (z, art, text) => {
    z.fertig = true; z.haken.checked = false; z.haken.disabled = true;
    ersetze(z.zustand, ' ', marke(art === 'gebucht' ? 'ok' : art === 'schon' ? 'ne' : art === 'geaendert' ? 'ca' : 'fe', T.sicher.marke[art]), text ? el('span', { class: 'klein' }, ' ', text) : null);
  };
  const auswerten = (teil, r) => {
    for (const e of r.ergebnisse || []) {
      const z = teil.find(x => x.f.id === e.id); if (!z) continue;
      if (e.ok && e.schon) { erg.schon.push(z); markiere(z, 'schon'); }
      else if (e.ok) { z.buchungen = e.buchungen || []; erg.gebucht.push(z); markiere(z, 'gebucht'); }
      else if (e.geaendert) { erg.geaendert.push(z); markiere(z, 'geaendert'); }
      else { erg.fehler.push(z); markiere(z, 'fehler', e.fehler && e.fehler.text); }
    }
  };
  knopfA.onclick = async () => {
    const auswahl = zeilen.filter(z => z.haken.checked && !z.fertig);
    laeuft = true; halt = false; zaehle(); ersetze(band); ersetze(ende);
    let abbruch = null;
    for (let i = 0; i < auswahl.length && !halt && !abbruch; i += PAKET) {
      let teil = auswahl.slice(i, i + PAKET), leer = 0;
      while (teil.length && !halt && !abbruch) {
        const fertig = () => auswahl.filter(z => z.fertig).length, vorher = teil.length;
        status.textContent = T.sicher.fortschritt(fertig(), auswahl.length);
        const r = await paketSenden(teil, {
          senden: async t => auswerten(t, await api('/api/pruefliste/sicher', { daten: { ids: t.map(z => z.f.id), pruef: Object.fromEntries(t.map(z => [String(z.f.id), z.f.pruef])) } })),
          offene: async () => new Set((await api('/api/pruefliste/sicher')).fragen.map(f => f.id)), id: z => z.f.id, erledigt: z => { erg.gebucht.push(z); markiere(z, 'gebucht'); },
          nochmal: v => { status.textContent = T.papiere.nochmal(v); }, angehalten: () => halt });
        if (r) abbruch = r.stumm ? T.sicher.unterbrochen(fertig(), auswahl.length) : fehlerText(r.fehler);
        teil = teil.filter(z => !z.fertig);
        leer = teil.length === vorher ? leer + 1 : 0;           // „offen“: der Server kam nicht dazu, gefahrlos noch einmal
        if (leer >= 5) abbruch = T.sicher.stockt;
      }
    }
    laeuft = false;
    if (abbruch) ersetze(band, fehlerBand(abbruch));
    status.textContent = T.papiere.bilanz(T.sicher.ergebnis(erg.gebucht.length), erg.geaendert.length + erg.fehler.length);
    ersetze(ende, endeEl(erg, () => dlg.close('ab')));
    zaehle(); fussPruefen();
    if (erg.gebucht.length || erg.schon.length) { await neuLaden(); nachlauf(); }
    if (schliessenNach) { dlg.close('ab'); toast(T.sicher.fertig(erg.gebucht.length)); }
  };
}

// Was am Ende verständlich dasteht: Zahlen in Sätzen, die Fragen mit neuer Lage verlinkt, das Gebuchte je Zeile zum Papier
function endeEl(erg, zu) {
  const fragen = zs => el('ul', { class: 'klein' }, zs.map(z => el('li', null, el('a', { href: adresse('belege', '', { t: 'pruefen', p: String(z.f.id) }), onclick: zu }, satz(z.f)))));
  return el('div', { class: 'sicher-ergebnis', role: 'status' },
    el('p', null, [T.sicher.satzGebucht(erg.gebucht.length), erg.schon.length ? T.sicher.satzSchon(erg.schon.length) : null,
      erg.geaendert.length ? T.sicher.satzGeaendert(erg.geaendert.length) : null, erg.fehler.length ? T.sicher.satzFehler(erg.fehler.length) : null].filter(Boolean).join(' ')),
    erg.geaendert.length ? el('div', null, el('b', null, T.sicher.entscheiden), fragen(erg.geaendert)) : null,
    erg.fehler.length ? el('div', null, el('b', null, T.sicher.fehlerTitel), fragen(erg.fehler)) : null,
    erg.gebucht.length ? el('details', { class: 'auf gruppe', id: 'sicherGebucht' }, el('summary', null, T.sicher.neueBuchungen(erg.gebucht.length)),
      el('ul', { class: 'klein' }, erg.gebucht.map(z => el('li', null, z.f.isin ? el('a', { href: seitenLink('papier', z.f.isin), onclick: zu }, satz(z.f)) : satz(z.f))))) : null);
}
