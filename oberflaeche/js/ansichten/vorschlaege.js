// Fertig vorbelegte Antworten des Servers zu einer Frage (api_formate 1.5, `vorschlaege`): je Vorschlag der Titel, die Annahme
// (`hinweis`) und genau die Felder, die zur Art gehören, vorbelegt und änderbar – Split: Tag und Verhältnis; Abspaltung und
// Sachdividende: Mutterpapier, Tag, Stück, Einstand; Eingang: Tag, Stück, Einstand (bei „Börsenwert am Tag“ ohne Einstand).
// Was in `fehlt` steht, muss ausgefüllt sein. Ohne Änderung geht ein Vorschlag mit leerem `fehlt` mit einem Klick.
import { el, ersetze } from '../dom.js';
import { E, papier } from '../daten.js';
import { datum, eur, stk, zeitpunkt } from '../format.js';
import { T } from '../texte.js';
import { hinweis, knopf } from '../ui/bausteine.js';
import { fehlerBand, zahlFeld } from '../ui/felder.js';
import { felderMarkieren, felderText } from '../ui/meldung.js';
import { depotFeld } from '../ui/depotfeld.js';
import { papierWahl } from './eingabe.js';
import { anWahl, kurzEl } from './fragebild.js';
import { MAENNLICH, ergebnis } from './fragen.js';
import { splitSatz } from './belege.js';


const MENGE = ['datum', 'stueck', 'netto'];
const FELDER = { split: ['datum', 'verh_z', 'verh_n'], abspaltung: ['gegen_isin', ...MENGE], sachdividende: ['gegen_isin', ...MENGE],
  einlieferung: MENGE, kauf: MENGE, verkauf: MENGE, knockout: MENGE, rueckzahlung: MENGE, auslieferung: MENGE, wahldividende: ['datum', 'stueck'] };
const ZAHL = { stueck: 'stueck', verh_z: 'stueck', verh_n: 'stueck', netto: 'betrag' };
const EINSTAND = ['einlieferung', 'kauf', 'abspaltung', 'sachdividende'];
const ERLOES = ['verkauf', 'knockout', 'rueckzahlung'];
const MIT_BETRAG = [...EINSTAND, ...ERLOES, 'auslieferung'];      // Vorgänge mit Stücken: der Knopf nennt auch das Geld
const marktwert = b => b.einstand_quelle === 'marktwert';
// Was Lotwise nur schätzt (Tag, Kaufpreis), ist nie der Hauptknopf, und der Knopf sagt es
const geschaetzt = v => (v.geschaetzt || []).length > 0;

// Ein Eingang ohne Kaufpreis bekommt den Börsenwert des Tages, sobald es einen Kurs gibt. Freiwillig ist der Kaufpreis darum nur, wenn
// keiner da ist (dann fehlt der Gewinn); sonst steht der Börsenwert als eigener Vorschlag daneben. Ein Abgang geht immer ohne Betrag
const OPTIONAL = { einlieferung: T.vorschlag.freiwillig, auslieferung: T.vorschlag.freiwilligErloes };
function feld(name, b, nr, pflicht, frei) {
  const netto = name === 'netto' ? EINSTAND.includes(b.art) ? T.vorschlag.einstand : b.art === 'auslieferung' ? T.vorschlag.uebertragswert : ERLOES.includes(b.art) ? T.vorschlag.erloes : null : null;
  const label = netto ? (frei && OPTIONAL[b.art] || (t => t))(netto) : T.felder[name] || name;
  if (name === 'datum') {
    const i = el('input', { class: 'feld', type: 'date', name, value: b.datum || '' });
    return { name, knoten: el('label', null, el('span', null, label), i), wert: () => i.value || null };
  }
  if (name === 'gegen_isin' || name === 'isin') {
    let isin = b[name] || null;
    const w = papierWahl({ wert: isin ? papier(isin).name : '', label, id: `${name}${nr}`, gewaehlt: i => { isin = i; } });
    w.input.name = name;
    return { name, knoten: w.knoten, wert: () => isin };
  }
  const z = zahlFeld({ name, art: ZAHL[name] || 'betrag', label, pflicht, wert: b[name] ?? null });
  return { name, knoten: z.knoten, wert: () => z.wert(), input: z.input, ok: () => z.lesen().ok };
}

// Eine vorausgefüllte Stückzahl aus dem Vergleich mit der Bank ist errechnet: Das steht am Feld
export function stueckWoher(p, stueck) {
  const d = p.daten || {};
  return d.bank != null && d.app != null && stueck != null && Math.abs(Math.abs(d.bank - d.app) - Number(stueck)) < 1e-6 ? T.vorschlag.stueckWoher(stk(d.bank), stk(d.app)) : null;
}

// was gebucht wird, in einer Zeile (auch die Werte, die kein eigenes Feld haben)
function zusammenfassung(b, felder) {
  const zeige = k => b[k] != null && b[k] !== '' && !felder.includes(k);
  return [T.art[b.art] || b.art, zeige('isin') ? papier(b.isin).name : null, zeige('datum') ? datum(b.datum) : null,
    zeige('stueck') ? T.papier.stk(stk(Number(b.stueck))) : null, zeige('netto') ? eur(Number(b.netto)) : null].filter(Boolean).join(', ');
}

// Die Buchungen, zu denen die Zeile gehören kann, als eine Auswahl, die passendste zuerst (so ordnet der Server); alle Angaben stehen unter
// „In Lotwise“. Der Knopf nennt die gewählte und ist bis zur Wahl gesperrt; vorgewählt ist nur eine einzige, die ganz passt
export const zuordenbar = p => (p.vorschlaege || []).filter(v => v.antwort === 'gehoert_zu' && v.zu);
export function zuordnenEl(p, antworte, band) {
  const vs = zuordenbar(p), Z = T.vorschlag.zu;
  if (!vs.length) return null;
  const grund = el('p', { class: 'muted klein', id: 'zuordnenGrund' }, Z.erst), was = z => T.art[z.art] || z.art, sicher = vs.length === 1 && !vs[0].zu.weicht_ab.length;
  const kn = knopf(Z.knopfLeer, { 'data-schreibt': '', 'data-antwort': 'gehoert_zu', disabled: true, 'aria-describedby': 'zuordnenGrund', onclick: () => antworte(p, 'gehoert_zu', gewaehlt().werte, band).catch(() => {}) });
  const gewaehlt = () => vs[Number(wahl.querySelector('input:checked').value)];
  const neu = () => { const z = gewaehlt().zu; kn.disabled = false; grund.hidden = true;
    kn.textContent = Z.knopf(was(z), datum(z.datum), z.netto != null ? eur(Math.abs(Number(z.netto))) : null, MAENNLICH.includes(z.art)); };
  const wahl = el('fieldset', { class: 'feldgruppe fr-wahl fr-zuordnen', onchange: neu }, el('legend', null, Z.welche(vs.length)),
    vs.map((v, i) => el('label', { class: 'schalter' }, el('input', { type: 'radio', name: 'zuordnen', value: i, checked: sicher }),
      el('span', null, vs.length > 1 ? T.fragen.eintrag.nte(i + 1) + ': ' : null, [T.fragen.vom(was(v.zu), datum(v.zu.datum)), v.zu.stueck == null ? null : T.papier.stk(stk(Number(v.zu.stueck))), v.zu.netto == null ? null : eur(Math.abs(Number(v.zu.netto))),
        v.zu.depot, v.zu.datei || (v.zu.erstellt ? Z.erfasst(zeitpunkt(v.zu.erstellt)) : Z.ohneBeleg)].filter(Boolean).join(', ')))),
    el('div', { class: 'fr-weg' }, kn, grund));
  if (sicher) neu();
  return wahl;
}

// antworte(p, antwort, werte, band) aus der Prüfansicht (übergeben, damit kein Kreis der Module entsteht). wahl: gleichwertige
// Antworten (geteilte Aktie oder eigener Zugang), keine davon hervorgehoben; hauptknopf: false, wenn die Frage auf nichts vom Nutzer wartet
export function vorschlaegeEl(p, antworte, band, { hauptknopf = true, wahl = false, nein = false } = {}) {
  const vs = (p.vorschlaege || []).filter(v => !zuordenbar(p).includes(v));
  if (!vs.length) return null;
  // Depotauswahl nur, wenn ein Vorschlag eine Buchung ohne Depot bringt (fehlt depot); „wie Vorschlag“ ohne werte braucht keins
  const ohneDepot = v => (v.fehlt || []).includes('depot') || !!(v.werte && v.werte.buchung && !v.werte.buchung.depot && p.depot === null);
  // Ein-Klick nur bei einklick (api_formate 1.5); der erste davon ist der Hauptknopf. Ohne einklick, aber vollständig: nur als
  // bewusste Wahl mit dem Hinweis, warum er nicht zur Bank passt
  const empf = vs.findIndex(v => v.empfohlen && v.einklick !== false && !geschaetzt(v));   // die App empfiehlt einen unter mehreren
  const haupt = wahl ? -1 : empf >= 0 ? empf : vs.findIndex(v => v.einklick !== false && !geschaetzt(v));
  const boerse = vs.some(v => v.werte && v.werte.buchung && marktwert(v.werte.buchung));   // gibt es „Börsenwert am Tag nehmen“?
  const df = vs.some(ohneDepot) ? depotFeld({ vorgabe: null, depots: p.depots, hinweis: p.depot_hinweis }) : null;
  // nein: Die Frage ist „Hast du den Beleg?“; davor steht „Ja, Beleg hochladen“, der Vorschlag ist das Nein.
  // Der Knopf nennt das Ergebnis mit seinen Werten; hießen zwei gleich, steht dahinter, worin sie sich unterscheiden
  const da = (((p.eintrag || {}).eintraege || [])[0] || {}).angaben || [], davor = (da.find(a => a.feld === 'stueck_vorher') || {}).wert, depots = da.filter(a => a.feld === 'stueck_depot').length, splitTag = (p.daten || {}).datum;
  const boersenwert = b => { if (!marktwert(b)) return null; const k = b.netto == null && E && b.isin && b.datum ? E.kursAm(b.isin, b.datum) : null, w = b.netto != null ? Number(b.netto) : k && Number(b.stueck) ? k * Number(b.stueck) : null; return w ? eur(Math.round(w * 100) / 100) : null; };
  const beschriften = (v, b = (v.werte && v.werte.buchung) || v.bucht) => {
    const V = T.vorschlag, preis = !!b && ['marktwert', 'steuer'].includes(b.einstand_quelle), tag = (v.geschaetzt || []).includes('datum') && !!b && b.datum === ((v.werte && v.werte.buchung) || v.bucht).datum;
    const summe = b && marktwert(b) ? boersenwert(b) : b && MIT_BETRAG.includes(b.art) && Number(b.netto) ? eur(Math.abs(Number(b.netto))) : null;
    const wie = !b ? null : [summe ? (preis ? V.preisMit : V.betragMit)(summe) : preis ? marktwert(b) ? V.wie.boersenwert : V.wie.geschaetzt : null, V.schaetzung(tag, preis && !!summe)].filter(Boolean).join(' ');
    if (p.unterart === 'split' && b && b.art === 'split' && Number(b.verh_z) && Number(b.verh_n)) return davor && b.datum === splitTag ? V.splitWird(stk(Number(davor)), stk(Number(davor) * b.verh_z / b.verh_n), depots) : V.splitSonst(T.splits.inWorten(Number(b.verh_z), Number(b.verh_n)));
    if (b && b.art === 'bezugsrecht' && b.isin) { const s = b.stueck ?? (((p.quelle || {}).angaben || []).find(a => a.feld === 'stueck') || {}).wert; if (s) return V.eintragen(V.rechte(stk(Number(s)), papier(b.isin).name)); }
    if (p.unterart === 'ignoriertes_depot' && b && b.art) return V.ja(V.eintragen(ergebnis({ ...b, datum: null })));
    if (b && b.art && ohneDepot(v)) return V.eintragen(df.wert() ? V.inDepot(ergebnis({ ...b, datum: null }), df.sel.selectedOptions[0].textContent) : ergebnis({ ...b, datum: null }));
    if (v.antwort === 'kennung_von' && v.werte && v.werte.isin) return V.zuordnen(papier(v.werte.isin).name);
    if (nein && v.antwort === 'von_hand' && b && b.art) return (zuordenbar(p).length ? V.keine : V.nein)(ergebnis({ ...b, stueck: null, datum: null }), Number(b.netto) ? eur(Math.abs(Number(b.netto))) : null);
    return b && b.art ? V.eintragen(ergebnis(b, wie)) : ['so_buchen', 'wie_vorschlag'].includes(v.antwort) ? V.eintragen(v.titel) : v.titel;
  };
  const namen_ = vs.map(v => beschriften(v));
  const roh = [...namen_], gleich = l => l.map((n, i) => l.indexOf(n) !== i || l.lastIndexOf(n) !== i);
  gleich(roh).forEach((g, i) => { if (g) namen_[i] = T.vorschlag.zusatz(roh[i], vs[i].titel); });
  const nochGleich = [...namen_];                              // auch danach gleich, etwa zwei Käufe am selben Tag zum selben Betrag: gezählt
  gleich(nochGleich).forEach((g, i) => { if (g) namen_[i] = T.vorschlag.nte(nochGleich[i], nochGleich.slice(0, i + 1).filter(n => n === nochGleich[i]).length); });
  const erst = [];                                          // [Nummer, leere Pflichtfelder, Satz]
  const freiwillig = b => !!b && (b.art === 'auslieferung' || b.art === 'einlieferung' && !boerse);
  const eintrag = (v, nr) => {
    // „depot“ in fehlt (Depot nicht eindeutig) fragt die Depotauswahl oben, nicht ein Feld je Vorschlag
    const b = (v.werte && v.werte.buchung) || null, art_ = b && b.art, fehlt = (v.fehlt || []).filter(n => n !== 'depot' && !(n === 'netto' && freiwillig(b)));
    const namen = b ? [...new Set([...(FELDER[b.art] || []).filter(n => !(n === 'netto' && marktwert(b))), ...fehlt, ...(v.fehlt || []).filter(n => n !== 'depot')])] : [];
    const felder = namen.map(n => feld(n, b, nr, fehlt.includes(n), freiwillig(b)));
    const kennung = v.antwort === 'kennung_von' && v.werte && v.werte.isin;
    const bucht = b || ['so_buchen', 'wie_vorschlag'].includes(v.antwort);
    const vorsicht = v.einklick === false && !fehlt.length;
    const bestaetigt = v.einklick !== false && !geschaetzt(v) && !(p.unterart === 'split' && v.antwort !== 'wie_vorschlag');      // ein Split, den die Depotauszüge nicht bestätigen, kommt als eigene Buchung
    const titel = kennung ? T.vorschlag.gehoertZu(papier(v.werte.isin).name) : (b || v.bucht || {}).art === 'split' && p.unterart === 'split' || p.unterart === 'ohne_depot' ? ergebnis(b || v.bucht) : v.titel, art = (b || v.bucht || {}).art;
    // Einstand aus dem Kurs des Bankberichts (kein Börsenkurs am Tag): deutlich sagen, woher der Wert kommt
    const ausBericht = b && marktwert(b) && b.netto != null;
    const kn = knopf(namen_[nr], { 'data-schreibt': '', 'data-vorschlag': String(nr), onclick: async () => {
      if (df) await df.bereit;
      const werte = JSON.parse(JSON.stringify(v.werte || {}));
      const leer = {};
      for (const f of felder) { const w = f.wert(); if (w == null || w === '') { if (fehlt.includes(f.name)) leer[f.name] = 'Pflichtfeld'; } else werte.buchung[f.name] = w; }
      if (df && ohneDepot(v) && df.fehlt()) leer.depot = 'Pflichtfeld';      // geklickt, bevor die Liste der Depots da war: gesperrt ist der Knopf erst danach
      if (df && ohneDepot(v) && df.wert() && werte.buchung) werte.buchung.depot = df.wert();
      if (Object.keys(leer).length) {
        const einstand = leer.netto && b && EINSTAND.includes(b.art), rest = { ...leer };
        if (einstand) delete rest.netto;
        ersetze(band, fehlerBand([einstand ? (boerse ? T.vorschlag.einstandFehltBoerse : T.vorschlag.einstandFehlt) : null, felderText(rest)].filter(Boolean).join(' ')));
        felderMarkieren(leer, kn.closest('.vorschlag')); return;
      }
      antworte(p, v.antwort, werte, band).catch(() => {});
    } }, nr === haupt && hauptknopf ? 'haupt' : '');
    // fehlt nur noch ein Betrag oder eine Zahl, ist der Knopf bis dahin gesperrt
    const leere = felder.filter(f => f.input && fehlt.includes(f.name)); if (leere.length) erst.push([nr, leere, leere.some(f => f.name === 'netto') ? EINSTAND.includes(art_) ? T.vorschlag.erstEinstand : T.vorschlag.erstErloes : T.vorschlag.erstZahl]);
    const anzeige = b || v.bucht || null;              // bei „wie Vorschlag“ zeigt bucht, was der Server anlegt (nur Anzeige)
    // wer Tag, Stück oder Verhältnis ändert, sieht am Knopf, was er dann einträgt
    const neu = () => { if (!b) return; const w = { ...b }; for (const f of felder) if (f.name !== 'gegen_isin') w[f.name] = f.wert(); kn.textContent = beschriften(v, w); };
    return el('div', { class: 'vorschlag', oninput: neu, onchange: neu }, el('h4', null, nr === haupt && !nein ? T.vorschlag.erster(titel) : titel),
      nr === haupt && bucht && !fehlt.length && bestaetigt ? el('p', null, T.fragen.passt) : bucht && b && v.einklick && geschaetzt(v) ? el('p', null, T.fragen.passtStueck(b.stueck ? T.papier.stk(stk(Number(b.stueck))) : null, marktwert(b))) : v.empfohlen ? el('p', null, T.vorschlag.empfohlen) : null,
      wahl && v.wahl && art ? el('p', null, art === 'split' ? T.fragen.wahl.split : T.fragen.wahl.zugang) : null,
      anzeige ? el('p', { class: 'klein vorschlag-was' }, zusammenfassung(anzeige, namen)) : null,
      v.hinweis && !splitSatz(p) ? ausBericht || vorsicht || v.datum_geschaetzt ? hinweis('', 'ca', T.meldung.hinweis, kurzEl(v.hinweis, {}, T.vorschlag.hinweisKurz)) : kurzEl(v.hinweis, { class: 'muted klein' }, T.vorschlag.hinweisKurz) : null,
      felder.length ? el('div', { class: 'formular eng zwei' }, felder.map(f => f.knoten)) : null, b && felder.some(f => f.name === 'stueck') && stueckWoher(p, b.stueck) ? el('p', { class: 'hilfe' }, stueckWoher(p, b.stueck)) : null, el('div', { class: 'knopfreihe' }, kn));
  };
  // der empfohlene zuerst, die übrigen unter „Oder“
  const alle = vs.map(eintrag);
  for (const [nr, leere, grund] of erst) anWahl(alle[nr].querySelector('[data-vorschlag]'), { an: leere.map(f => f.input), frei: () => leere.every(f => f.ok()), grund });
  if (df) df.bereit.then(() => { if (!df.knoten.hidden) vs.forEach((v, i) => { if (ohneDepot(v)) anWahl(alle[i].querySelector('[data-vorschlag]'), { an: [df.sel], frei: () => !df.fehlt(), name: () => vs.length > 1 && namen_[i] !== roh[i] ? T.vorschlag.zusatz(beschriften(v), v.titel) : beschriften(v), grund: T.vorschlag.erstDepot }); }); });
  // gleichwertige Antworten: erst die Art wählen, dann nur ihr Formular
  if (wahl) {
    alle.forEach(x => { x.hidden = true; });
    const radios = vs.map((v, i) => el('label', { class: 'schalter' }, el('input', { type: 'radio', name: 'was-war-es', value: i, onchange: () => alle.forEach((x, j) => { x.hidden = i !== j; }) }), v.titel));
    return el('section', { class: 'vorschlaege', 'aria-label': T.vorschlag.titel }, df && df.knoten, el('fieldset', { class: 'feldgruppe fr-wahl' }, el('legend', null, T.vorschlag.artFrage), radios), alle);
  }
  const uebrig = [...alle], erster = haupt >= 0 ? uebrig.splice(haupt, 1) : [];
  return el('section', { class: 'vorschlaege', 'aria-label': T.vorschlag.titel }, df && df.knoten, erster, erster.length && uebrig.length ? el('h3', null, T.vorschlag.oder) : null, uebrig);
}
