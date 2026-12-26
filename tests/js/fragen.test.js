// Die Fragen auf „Belege“: Jede Art und Unterart, die der Server stellt, hat einen Titel und einen Satz in Alltagssprache,
// höchstens einen Hauptknopf und verliert keine Antwort. Die Liste wird mit dem Server verglichen, damit keine neue Art untergeht.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { WURZEL } from './helfer.js';
import { T } from '../../oberflaeche/js/texte.js';
import { VERBORGEN } from '../../oberflaeche/js/format.js';
import { EIGENE, buchungNr, frage, zusaetze, zusatz } from '../../oberflaeche/js/ansichten/fragen.js';
import { gegenueber, kuerzen } from '../../oberflaeche/js/ansichten/fragebild.js';

const quelle = path.join(WURZEL, 'lotwise');
const py = fs.readdirSync(quelle, { recursive: true }).filter(f => f.endsWith('.py')).map(f => fs.readFileSync(path.join(quelle, f), 'utf8')).join('\n');
const pruefliste = fs.readFileSync(path.join(quelle, 'einlesen', 'pruefliste.py'), 'utf8');
const ANTWORTEN = Object.fromEntries([...pruefliste.split('ANTWORTEN = {')[1].split('\n}')[0].replace(/\r/g, '').matchAll(/"(\w+)": \[([^\]]*)\]/g)].map(m => [m[1], [...m[2].matchAll(/"(\w+)"/g)].map(x => x[1])]));

const LISTE = { unbekanntes_layout: ['unbekannt', 'unlesbar', 'fehler', 'layout', 'regel', 'mehrere_belege', 'neues_depot', 'neues_konto', 'anrecht', 'anrecht_dividende', 'neu_gelesen', 'derselbe_umsatz', 'ankuendigung', 'luecke'],
  rechenprobe: [null, 'neu_gelesen', 'waehrung', 'devisenkurs_fehlt'], unbekanntes_papier: [null], doppelt_verdacht: [null, 'kandidat', 'locker', 'fassung', 'anderes_depot', 'neuabrechnung', 'zusammenfassung', 'geloest', 'zweimal_gebucht'],
  eingang_ohne_beleg: [null, 'storno_ohne_original', 'teilstorno', 'ohne_papier', 'ohne_depot', 'ignoriertes_depot', 'betrag', 'dividende', 'sonstiges'], beleg_fehlt: [null, 'kauf', 'verkauf', 'dividende', 'betrag', 'beleg_wartet'],
  kapitalmassnahme: [null, 'konto', 'split', 'unechter_split', 'split_verdacht', 'ankuendigung', 'tag_pruefen', 'steuer_pruefen', 'gutschrift_pruefen', 'anrecht_pruefen', 'rueckzahlung_wartet'],
  einstand_offen: [null, 'erloes_offen', 'pruefen', 'uebertrag_abweichung'], bestand_abweichung: [null, 'ueberverkauf'],
  kurs_unplausibel: [null, 'quelle_pruefen', 'anderes_papier', 'waehrungswechsel', 'keine_kurse', 'kurs_veraltet', 'einheitenwechsel'] };
const p = (art, unterart, mehr = {}) => ({ id: 1, art, unterart, text: 'Satz des Servers.', status: 'offen', antworten: ANTWORTEN[art] || ['ignorieren'], daten: {}, vorschlaege: [], ...mehr });

test('die Liste nennt jede Art und Unterart, die im Server steht', () => {
  assert.deepEqual(Object.keys(LISTE).sort(), Object.keys(ANTWORTEN).sort());
  const da = new Set(Object.entries(LISTE).flatMap(([a, us]) => us.map(u => a + '/' + u)));
  const gefunden = [...py.matchAll(/(?:Problem\(|_pruefpunkt\(c, )"(\w+)", "(\w+)", /g)].map(m => m[1] + '/' + m[2]).filter(k => k.split('/')[0] in ANTWORTEN);
  assert.ok(gefunden.length > 15, String(gefunden.length));
  assert.deepEqual([...new Set(gefunden)].filter(k => !da.has(k)), []);
});

test('jede Art und Unterart hat Titel, Satz und höchstens einen Hauptknopf; keine Antwort bleibt ohne Namen', () => {
  for (const [art, us] of Object.entries(LISTE)) for (const u of us) {
    const f = frage(p(art, u)), wo = art + '/' + u;
    assert.ok(f.titel && f.titel !== T.fragen.sonst.titel, wo + ' ohne Titel');
    assert.ok(f.satz && !/undefined|null|NaN/.test(f.titel + f.satz), wo + ': ' + f.titel + ' ' + f.satz);
    assert.ok(f.haupt === null || typeof f.haupt === 'string', wo);
    assert.ok(f.neben.length <= 3, wo + ': mehr als drei normale Knöpfe');
    const alle = [f.haupt, ...f.neben, ...f.leise].filter(Boolean);
    assert.equal(new Set(alle).size, alle.length, wo);
    for (const a of alle) assert.ok(f.name(a) && !/undefined|null/.test(f.hilfe(a)), wo + ': ' + a + ' ohne Name');
    assert.ok(alle.includes('spaeter'), wo + ' ohne „Später entscheiden“');
  }
});

test('Lücken nennen ihren Grund', () => {
  const titel = g => frage(p('unbekanntes_layout', 'luecke', { daten: { grund: g } })).titel;
  assert.deepEqual(['betrag', 'ohne_buchung', 'abweichung', 'ignoriert', 'ungebucht'].map(titel),
    ['Welcher Betrag stimmt?', 'Wofür war diese Zahlung?', 'Welche Werte stimmen?', 'Diesen Beleg eintragen?', 'Diesen Beleg eintragen?']);
});

test('Beleg schon gebucht, Buchung außer Kraft oder geändert: eigene Frage, der Hauptknopf sagt, was er tut', () => {
  const luecke = daten => p('unbekanntes_layout', 'luecke', { daten: { grund: 'abweichung', ...daten } });
  const dok = { dokument: { dateiname: 'z.pdf' }, buchungen: [{ id: 8, rolle: 'bestaetigung' }, { id: 7, rolle: 'haupt' }], extrakte: [{ proben: [{ name: 'netto', soll: '1.00', ist: '2.00', ok: false }], daten: { vorgaenge: [{}] } }] };
  const tot = frage(luecke({ ausser_kraft: [7] }), dok);                       // die Rechnung geht nicht auf: hält hier nicht auf
  assert.equal(tot.titel, 'Soll diese Buchung wieder zählen?');
  assert.equal(tot.satz, 'Du hast die Buchung zu diesem Beleg zurückgenommen.');
  assert.deepEqual([tot.haupt, tot.name(tot.haupt)], ['so_buchen', 'Wieder mitzählen']);
  assert.deepEqual(tot.neben.map(tot.name), ['Zurückgenommen lassen …']);
  const anders = frage(luecke({ bleibt: true }), dok);
  assert.equal(anders.titel, 'Welche Werte stimmen?');
  assert.equal(anders.haupt, null);                                             // was stimmt, weiß nur der Nutzer
  assert.deepEqual(anders.neben.slice(0, 1).map(anders.name), ['Werte selbst eintragen …']);
  assert.equal(buchungNr(luecke({ bleibt: true }), dok), 7);
  for (const f of [tot, anders]) {
    const alle = [f.haupt, ...f.neben, ...f.leise].filter(Boolean);
    assert.ok(!alle.includes('werte_buchen'), 'von Hand entstünde eine zweite Buchung');
    assert.ok(alle.includes('spaeter') && alle.includes('ignorieren'));
    for (const a of alle) assert.ok(f.name(a) && (a === 'buchung' || f.hilfe(a)), a);   // „Werte selbst eintragen …“ sagt schon alles
  }
});

test('derselbe Beleg noch einmal, seine Buchung ist außer Kraft: jetzt buchen oder nur dazulegen', () => {
  const f = frage(p('doppelt_verdacht', 'fassung', { daten: { dokument_id: 3, ausser_kraft: [7] } }));
  assert.equal(f.titel, 'Diesen Beleg eintragen?');
  assert.match(f.satz, /seine Buchung ist zurückgenommen/);
  assert.deepEqual([f.haupt, f.name(f.haupt)], ['weiterer', 'Beleg eintragen']);
  assert.deepEqual(f.neben.map(f.name), ['Nein, nur dazulegen']);
  assert.equal(frage(p('doppelt_verdacht', 'fassung', { daten: { dokument_id: 3 } })).haupt, null);      // zwei Fassungen: weiter gleichrangig
});

test('Beleg zweimal gebucht: was gerade zählt, bestimmt die Frage', () => {
  const eintrag = { eintraege: [{ buchung_id: 1, angaben: [{ feld: 'art', typ: 'art', wert: 'kauf' }, { feld: 'datum', typ: 'tag', wert: '2026-03-10' }] }], weitere: 0 };
  const zwei = beide => frage(p('doppelt_verdacht', 'zweimal_gebucht', { antworten: ['ausser_kraft', 'erledigt'], daten: { buchungen: [1, 2], beide }, eintrag }));
  assert.deepEqual([zwei(true).titel, zwei(true).name('ausser_kraft'), zwei(true).name('erledigt')], ['Dieser Beleg ist zweimal eingetragen', '2. Buchung zurücknehmen', 'Beide zählen lassen']);
  assert.deepEqual([zwei(false).titel, zwei(false).name('ausser_kraft'), zwei(false).name('erledigt')], ['Soll die 2. Buchung zählen?', '2. Buchung zurücknehmen', '2. Buchung weiter zählen lassen']);
  assert.deepEqual([zwei(false).haupt, zwei(false).neben], [null, ['ausser_kraft', 'erledigt']]);        // danach zählte gar keine mehr: nichts empfehlen
  assert.deepEqual([zwei(true).haupt, zwei(true).neben], ['ausser_kraft', ['erledigt']]);
  for (const f of [zwei(true), zwei(false)]) {
    assert.ok(f.satz.split(' ').length <= 12, f.satz);
  }
});

test('Einzahlung von Hand gegen den Kontoauszug: jeder Knopf nennt Zahlung und Ergebnis', () => {
  const z = { bewegung: 5, buchungstag: '2026-03-04', betrag: 505, waehrung: 'EUR' };
  const f = (grund, zeilen, mehr = {}) => frage(p('doppelt_verdacht', 'kontobuchung', { antworten: ['dieselbe', 'andere', 'ausser_kraft'], daten: { kontobuchung: 1, grund, art: 'einzahlung', buchungstag: '2026-03-03', betrag: 500, waehrung: 'EUR', bankkonto_name: 'Giro', zeilen, ...mehr } }));
  const g = f('betrag', [z]), namen = x => [x.haupt, ...x.neben].filter(Boolean).map(x.name);
  assert.deepEqual(namen(g), ['Dieselbe: 505,00 € laut Konto nehmen', 'Zwei Zahlungen: beide zählen (1.005,00 €)']);
  assert.deepEqual(namen(f('fehlt', [])), ['Einzahlung über 500,00 € zählen lassen', 'Einzahlung über 500,00 € zurücknehmen']);
  assert.match(f('konto', [z], { ziel_name: 'Konto …9901' }).name('dieselbe'), /Bankkonten zusammenlegen …$/);
});

test('unbekannte Art eines neueren Servers: Satz des Servers, alle Antworten normal, kein Hauptknopf', () => {
  const f = frage(p('etwas_neues', null, { antworten: ['a', 'b', 'c'] }));
  assert.equal(f.titel, 'Das braucht deinen Blick');
  assert.equal(f.satz, 'Satz des Servers.');
  assert.equal(f.haupt, null);
  assert.deepEqual(f.neben, ['a', 'b', 'c']);
});

test('was von selbst wartet, hat keinen Hauptknopf', () => {
  for (const [art, u, titel] of [['unbekanntes_layout', 'anrecht_dividende', 'Wartet auf den Zugang des Anrechts'], ['kapitalmassnahme', 'ankuendigung', 'Wartet auf die Abrechnung'], ['eingang_ohne_beleg', 'storno_ohne_original', 'Wartet auf den stornierten Beleg'],
    ['doppelt_verdacht', 'neuabrechnung', 'Wartet auf das Storno der alten Abrechnung'], ['rechenprobe', 'devisenkurs_fehlt', 'Wartet auf den Devisenkurs'], ['kapitalmassnahme', 'rueckzahlung_wartet', 'Wartet auf die Abrechnung der Rückzahlung'], ['bestand_abweichung', 'ueberverkauf', 'Wartet auf den früheren Kauf'], ['beleg_fehlt', 'beleg_wartet', 'Wartet auf den Beleg, den du hochgeladen hast']]) {
    const f = frage(p(art, u, { wartet: true }));
    assert.equal(f.titel, titel);
    assert.equal(f.haupt, null, u);
    assert.deepEqual(f.neben, [], u);
  }
});

test('Gratisaktien oder Split: gleichrangig, kein Hauptknopf', () => {
  const v = (titel, art) => ({ titel, wahl: true, einklick: false, werte: { buchung: { art } }, fehlt: [] });
  const f = frage(p('bestand_abweichung', null, { daten: { bank: 40, app: 10, stichtag: '2024-03-31' }, vorschlaege: [v('Gratisaktien', 'gratisaktien'), v('Split 4:1', 'split')] }));
  assert.equal(f.titel, 'Wie kamen diese Stücke ins Depot?');
  assert.equal(f.haupt, null);
});

test('Bestand: der Titel nennt den Unterschied, der Satz die Richtung; die Zahlen stehen in Quelle und Eintrag', () => {
  const f = frage(p('bestand_abweichung', null, { daten: { bank: 12.5, app: 10, stichtag: '2024-03-31' } }));
  assert.equal(f.titel, 'Warum hast du 2,5 Stück mehr?');
  assert.equal(f.satz, 'Die Bank zählt mehr Stücke, als eingetragen sind.');
  assert.equal(f.rechnung, null);
});

test('Kontoauszug, der nicht aufgeht: Kontostand, Ein- und Ausgänge, errechnet, laut Bank, Unterschied', () => {
  const dok = { dokument: { dateiname: 'e12.pdf' }, extrakte: [{ proben: [{ name: 'saldo', soll: '1090.00', ist: '1100.00', ok: false }],
    daten: { auszug: { saldo_alt: '1000.00', saldo_neu: '1100.00', von: '2024-01-01', bis: '2024-01-31', waehrung: 'EUR' }, konto_umsaetze: [{ betrag: '150.00' }, { betrag: '-60.00' }] } }] };
  const f = frage(p('rechenprobe', null), dok);
  assert.equal(f.titel, 'Fehlt auf diesem Kontoauszug eine Buchung?');
  assert.match(f.satz, /kommt auf 10,00 € weniger, als die Bank/);
  assert.deepEqual(f.rechnung.zeilen.map(z => z.text), ['1.000,00 €', '+150,00 €', '−60,00 €', '1.090,00 €', '1.100,00 €']);
  assert.deepEqual([f.rechnung.schluss.text, f.rechnung.schluss.art], ['+10,00 €', 'offen']);
  assert.equal(f.haupt, null);                                                  // errechnet: ein Vorschlag, nicht die Empfehlung
  assert.deepEqual([f.neben[0], f.name('korrigieren')], ['korrigieren', 'Fehlende 10,00 € eintragen …']);
  VERBORGEN.an = true;
  try { const v = frage(p('rechenprobe', null), dok); assert.ok(!/\d,\d\d/.test(v.satz + v.rechnung.zeilen.map(z => z.text).join())); } finally { VERBORGEN.an = false; }
});

test('Rechnung auf dem Beleg: laut Beleg, errechnet, Unterschied', () => {
  const dok = { dokument: { dateiname: 'a.pdf' }, extrakte: [{ proben: [{ name: 'netto', soll: '36.97', ist: '36.99', ok: false }], daten: { vorgaenge: [{ brutto_eur: '50.00', kest_eur: '13.03' }] } }] };
  const f = frage(p('rechenprobe', null), dok);
  assert.equal(f.titel, 'Stimmt die Rechnung auf diesem Beleg?');
  assert.equal(f.satz, 'Der Beleg sagt 36,99 €, errechnet sind 36,97 €.');
  assert.deepEqual(f.rechnung.zeilen.slice(-2).map(z => z.text), ['36,97 €', '36,99 €']);
  assert.equal(f.rechnung.schluss.text, '+0,02 €');
});

test('jede Art sagt, ob ihre Antwort ein Wert ist und womit man ihn selbst eingibt', () => {
  const arten = Object.keys(T.fragen.art).filter(k => !k.startsWith('wartet/'));
  assert.deepEqual(arten.filter(k => !(k in EIGENE)), [], 'ohne Eintrag in EIGENE (fragen.js)');
  assert.deepEqual(Object.keys(EIGENE).filter(k => !arten.includes(k)), []);
});

const woerter = t => t.trim().split(/\s+/).length;
test('der Zweifel hat höchstens 12 Wörter, die Erklärung dazu höchstens 45', () => {
  const w = { papier: 'Beispiel AG', tag: '01.02.2026', tagAlt: '21.09.2023', tagNeu: '12.09.2023', diff: '5', mehr: true, bank: '5', waehrung: 'US-Dollar', soll: '1,00 €', ist: '2,00 €', probeDiff: '1,00 €', fehlt: 'Endbetrag', tage: 40, wessen: 'dieses Belegs', angekuendigt: 'Dividende', belege: 3, was: 'diesem Kauf' };
  for (const [k, a] of Object.entries(T.fragen.art)) for (const [teil, grenze] of [['satz', 12], ['mehr', 45]]) {
    const t = typeof a[teil] === 'function' ? a[teil](w) : a[teil];
    if (t) assert.ok(woerter(t) <= grenze, `${k}, ${teil}: ${woerter(t)} Wörter: ${t}`);
  }
});

test('Sammelwörter sind keine Antwort', () => {
  const texte = JSON.stringify([T.fragen.art, T.fragen.knopf, T.vorschlag], (_, v) => typeof v === 'function' ? String(v) : v);
  assert.ok(!/['"`](Trotzdem so eintragen|So eintragen|Übernehmen|Zuordnen|OK)['"`]/.test(texte));
});

test('Stückzahl und Tag eines fehlenden Kaufpreises kommen vom Server, auch wenn das Depot noch nicht geladen ist', () => {
  const x = p('einstand_offen', null, { buchung_id: 7, eintrag: { eintraege: [{ buchung_id: 7, angaben: [{ feld: 'datum', typ: 'tag', wert: '2024-02-05' }, { feld: 'stueck', typ: 'stueck', wert: '30' }] }], weitere: 0 } });
  assert.equal(frage(x).titel, 'Was haben diese 30 Stück gekostet?');
  assert.match(zusatz(x), /05\.02\.2024$/);
});

test('Beleg mit Buchung, der abweicht: korrigieren oder lassen, nie eine zweite Buchung daneben', () => {
  const angaben = [{ feld: 'art', typ: 'art', wert: 'kauf' }, { feld: 'datum', typ: 'tag', wert: '2026-03-10' }];
  const f = frage(p('unbekanntes_layout', 'luecke', { daten: { grund: 'abweichung' }, eintrag: { eintraege: [{ art: 'buchung', buchung_id: 7, angaben }], weitere: 0 } }),
    { dokument: { dateiname: 'a.pdf' }, buchungen: [{ id: 7, rolle: 'haupt' }], extrakte: [{ proben: [], daten: { vorgaenge: [{}] } }] });
  assert.equal(f.haupt, null);
  assert.equal(f.name('buchung'), 'Werte selbst eintragen …');
  const alle = [f.haupt, ...f.neben, ...f.leise];
  assert.ok(!alle.includes('so_buchen') && !alle.includes('werte_buchen'), String(alle));
  assert.equal(f.name('ignorieren'), 'Buchung so lassen …');
});

test('lange Hinweise: ein kurzer Satz, der Rest zum Nachlesen, nichts geht verloren', () => {
  assert.deepEqual(kuerzen('Das ist kurz.'), ['Das ist kurz.', '']);
  assert.deepEqual(kuerzen('Kurs vom 10. März, z. B. aus dem Bericht. Prüfe ihn bitte.'), ['Kurs vom 10. März, z. B. aus dem Bericht.', 'Prüfe ihn bitte.']);
  assert.deepEqual(kuerzen('Kein Beleg: die Bank nennt nur den Bestand'), ['Kein Beleg.', 'Die Bank nennt nur den Bestand']);
  const lang = 'Dieser Satz ist mit Absicht so lang geraten, dass ihn niemand auf einen Blick lesen mag. Ende.';
  assert.deepEqual(kuerzen(lang, 'Bitte prüfen.'), ['Bitte prüfen.', lang]);
});

test('Quelle und Eintrag: verschiedene Werte sind auf beiden Seiten markiert, gleiche nicht', () => {
  const [a, b] = gegenueber([{ feld: 'betrag', wert: 10 }, { feld: 'datum', wert: '2026-03-01' }], [{ feld: 'betrag', wert: '10.00' }, { feld: 'datum', wert: '2026-03-02' }, { feld: 'beleg', wert: 'ja' }]);
  assert.deepEqual([a, b].map(l => l.map(x => !!x.abweichend)), [[false, true], [false, true, false]]);
});

test('zwei ähnliche Fragen jeder Art stehen in einer Liste nie mit demselben Text', () => {
  const quelle = (stueck, betrag) => ({ art: 'beleg', dokumente: [], angaben: [{ feld: 'name', typ: 'text', wert: 'Muster AG' }, { feld: 'datum', typ: 'tag', wert: '2026-03-01' }, { feld: 'stueck', typ: 'stueck', wert: stueck }, { feld: 'betrag', typ: 'betrag', wert: betrag }] });
  for (const [art, us] of Object.entries(LISTE)) for (const u of us) {
    const paar = (a, b) => zusaetze([{ p: p(art, u, { id: 1, dokument_id: 7, quelle: a }) }, { p: p(art, u, { id: 2, dokument_id: 8, quelle: b }) }]);
    const [x, y] = paar(quelle(5, 50), quelle(6, 60)), [v, w] = paar(quelle(5, 50), quelle(5, 50));
    assert.notEqual(x, y, art + '/' + u); assert.notEqual(v, w, art + '/' + u);
    assert.match(w, /Beleg 8$/, art + '/' + u); assert.doesNotMatch(v + w, /Frage \d/);
    assert.ok(!/undefined|null/.test(x + v), x + ' ' + v);
  }
  VERBORGEN.an = true;
  try {
    const l = zusaetze([{ p: p('beleg_fehlt', 'kauf', { id: 1, dokument_id: 7, quelle: quelle(5, 50) }) }, { p: p('beleg_fehlt', 'kauf', { id: 2, dokument_id: 8, quelle: quelle(6, 60) }) }]);
    assert.ok(new Set(l).size === 2 && !/50|60|[56] Stück/.test(l.join()), l.join(' | '));
  } finally { VERBORGEN.an = false; }
});
