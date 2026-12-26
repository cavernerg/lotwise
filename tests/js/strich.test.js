// Welcher Strich unter einer Summe steht: Der Doppelstrich ist ein Versprechen. Jede Bedingung einmal verletzt, einmal ohne Angabe.
import test from 'node:test';
import assert from 'node:assert/strict';
import { kontozahlen, strich, allesBelegt } from '../../oberflaeche/js/rechnen.js';

const A = 'ZZ00AAAA0001', B = 'ZZ00BBBB0002';
const teil = m => ({ buchung_id: 2, ohne_beleg: false, beleg: 'dok/2', korrigiert: [], probe: 'ok', offene_fragen: 0, ...m });
const kauf = (m = {}, ab = {}, er = {}) => ({ ...teil(), id: 1, buchung_id: 1, isin: A, depot: 'eigen', rest: 5, einstand: 100, einstand_offen: false, erloes_offen: false,
  einstand_quelle: 'abrechnung', abgaenge: [teil(ab)], ertraege: [teil({ buchung_id: 3, ...er })], ...m });
const lage = (m = {}) => ({ umfang: 'gesamt', tranchen: [kauf()], papiere: { [A]: { offene_fragen: 0 } }, kursstand: { [A]: { datum: '2026-12-15', veraltet: false } },
  status: { pruefliste: { offen: 0 }, belege: { wartend: 0 }, abgleich: { je_depot: [{ depot_id: 'eigen', stichtag: '2026-09-30', abweichungen: 0 }] },
    stoerungen: [], kontobewegungen: null },
  konto: { gilt: true, vorschlaege: 0 }, ...m });
const mitStatus = m => lage({ status: { ...lage().status, ...m } });
const kurz = s => [s.art, s.grund, s.n];
const UMFANG = ['kauf', 'papier', 'zahlungen', 'gesamt'];

test('alles belegt: doppelt, in jedem Umfang', () => {
  for (const umfang of UMFANG) assert.deepEqual(kurz(strich(lage({ umfang }))), ['belegt', null, 0], umfang);
  assert.equal(allesBelegt(kauf()), true);
});

test('ohne die Angaben des Servers nie doppelt', () => {
  for (const feld of ['probe', 'offene_fragen', 'ohne_beleg', 'korrigiert']) for (const umfang of UMFANG) {
    for (const t of [kauf({ [feld]: undefined, ertraege: [teil({ [feld]: undefined })] }), kauf({}, { [feld]: undefined }, { [feld]: undefined })])
      assert.deepEqual([strich(lage({ umfang, tranchen: [t] })).art, strich(lage({ umfang, tranchen: [t] })).grund], ['offen', 'unbekannt'], feld + ' ' + umfang);
  }
  assert.equal(strich({ umfang: 'gesamt', tranchen: [kauf()] }).art, 'offen');
  assert.equal(strich({ umfang: 'kauf', tranchen: [kauf()] }).art, 'offen');
  assert.equal(strich().art, 'einfach');
});

for (const [name, t, grund] of [
  ['Kaufpreis fehlt', kauf({ einstand: null, einstand_offen: true }), 'preisFehlt'], ['Erlös fehlt', kauf({ erloes_offen: true }), 'erloesFehlt'],
  ['geschätzt', kauf({ einstand_quelle: 'marktwert' }), 'geschaetzt'], ['Kauf ohne Beleg', kauf({ ohne_beleg: true, probe: null }), 'belegFehlt'],
  ['Verkauf ohne Beleg', kauf({}, { ohne_beleg: true, probe: null }), 'belegFehlt'], ['Dividende ohne Beleg', kauf({}, {}, { ohne_beleg: true, probe: null }), 'belegFehlt'],
  ['Devisenkurs der EZB', kauf({ fx: 'ezb' }), 'devisenkurs'], ['Devisenkurs der EZB am Ertrag', kauf({}, {}, { fx: 'ezb' }), 'devisenkurs'],
  ['trotzdem gebucht', kauf({ probe: 'bestaetigt' }), 'probe'], ['nicht nachgerechnet', kauf({ probe: null }), 'unbekannt'],
  ['offene Frage', kauf({ offene_fragen: 2 }), 'frage']])
  test('gestrichelt: ' + name, () => {
    for (const umfang of ['kauf', 'papier', 'gesamt']) assert.deepEqual([strich(lage({ umfang, tranchen: [t] })).art, strich(lage({ umfang, tranchen: [t] })).grund], ['offen', grund], umfang);
  });

test('fehlende Angaben zum Kaufpreis gelten als verletzt', () => {
  for (const feld of ['einstand', 'einstand_offen', 'erloes_offen', 'einstand_quelle', 'rest']) assert.equal(strich(lage({ tranchen: [kauf({ [feld]: undefined })] })).art, 'offen', feld);
});

test('Zahlungen: nur die Zahlungen zählen, jede einmal', () => {
  const schlecht = { einstand: null, einstand_offen: true, ohne_beleg: true, probe: null, offene_fragen: 3 };
  assert.equal(strich({ umfang: 'zahlungen', tranchen: [kauf(schlecht, { ohne_beleg: true })] }).art, 'belegt');
  const ohne = { ohne_beleg: true, probe: null };
  assert.deepEqual(kurz(strich({ umfang: 'zahlungen', tranchen: [kauf({}, {}, ohne), kauf({ id: 9 }, {}, ohne), kauf({}, {}, { ...ohne, buchung_id: 4 })] })), ['offen', 'belegFehlt', 2]);
});

test('Kurs: nur, solange Stücke da sind', () => {
  const alt = { [A]: { datum: '2026-11-02', veraltet: true } };
  const s = strich(lage({ umfang: 'kauf', kursstand: alt }));
  assert.deepEqual([s.art, s.grund, s.datum], ['offen', 'kurs', '2026-11-02']);
  assert.deepEqual([strich(lage({ kursstand: {} })).grund, strich(lage({ kursstand: {} })).datum], ['kurs', null]);
  assert.equal(strich(lage({ kursstand: { [A]: { datum: '2026-11-02' } } })).grund, 'unbekannt');
  assert.equal(strich(lage({ kursstand: undefined })).grund, 'unbekannt');
  assert.equal(strich(lage({ umfang: 'papier', kursstand: alt, tranchen: [kauf({ rest: 0 })] })).art, 'belegt');
});

test('was sich von selbst löst, ist keine Frage, verhindert aber den Doppelstrich', () => {
  for (const umfang of UMFANG) {
    const w = { offene_fragen: 2, fragen_wartend: 2 };
    assert.deepEqual([strich(lage({ umfang, tranchen: [kauf(w, {}, w)] })).art, strich(lage({ umfang, tranchen: [kauf(w, {}, w)] })).grund], ['offen', 'stoerung'], umfang);
  }
  assert.deepEqual(kurz(strich(lage({ umfang: 'kauf', tranchen: [kauf({ offene_fragen: 3, fragen_wartend: 1 })] }))), ['offen', 'frage', 2]);
  assert.deepEqual(kurz(strich(lage({ umfang: 'papier', papiere: { [A]: { offene_fragen: 5, fragen_wartend: 1 } }, tranchen: [kauf({ offene_fragen: 3, fragen_wartend: 1 })] }))), ['offen', 'frage', 4]);
  assert.deepEqual(kurz(strich(mitStatus({ pruefliste: { offen: 6, wartend: 2 } }))), ['offen', 'frage', 4]);
  assert.equal(strich(mitStatus({ pruefliste: { offen: 2, wartend: 2 } })).grund, 'stoerung');
});

test('Gesamt: Fragen, Kontoauszüge, Vergleich mit der Bank, Störungen', () => {
  assert.deepEqual(kurz(strich(mitStatus({ pruefliste: { offen: 6 } }))), ['offen', 'frage', 6]);
  assert.equal(strich(mitStatus({ belege: { wartend: 1 } })).grund, 'stoerung');
  assert.equal(strich(lage({ konto: { gilt: false } })).grund, 'konto');
  assert.deepEqual(kurz(strich(lage({ konto: { gilt: true, vorschlaege: 2 } }))), ['offen', 'vorlaeufig', 2]);     // die Auszüge sind da
  assert.equal(strich(mitStatus({ abgleich: { je_depot: [{ depot_id: 'eigen', abweichungen: 1 }] } })).abweichung, true);
  assert.deepEqual([strich(mitStatus({ abgleich: { je_depot: [] } })).grund, strich(mitStatus({ abgleich: { je_depot: [] } })).abweichung], ['abgleich', false]);
  assert.equal(strich(lage({ tranchen: [kauf(), kauf({ id: 5, depot: 'kind' })] })).grund, 'abgleich');
  assert.equal(strich(lage({ tranchen: [kauf(), kauf({ id: 5, depot: 'alt', rest: 0 })] })).art, 'belegt');     // leeres Depot: nichts zu vergleichen
  assert.equal(strich(mitStatus({ stoerungen: [{ art: 'neupruefung', eigen: true }] })).grund, 'stoerung');
  assert.equal(strich(mitStatus({ stoerungen: [{ art: 'neupruefung', eigen: false }] })).art, 'belegt');        // ein anderes Konto
  assert.equal(strich(mitStatus({ kontobewegungen: { laeuft: true } })).grund, 'stoerung');
  assert.equal(strich(mitStatus({ kontobewegungen: { laeuft: false } })).art, 'belegt');
  for (const k of ['pruefliste', 'belege', 'abgleich', 'stoerungen', 'kontobewegungen']) assert.equal(strich(mitStatus({ [k]: undefined })).grund, 'unbekannt', k);
  for (const konto of [undefined, {}, { gilt: true }]) assert.equal(strich(lage({ konto })).grund, 'unbekannt');
  // ein einzelner Kauf verspricht davon nichts
  assert.equal(strich(lage({ umfang: 'kauf', status: undefined, konto: undefined })).art, 'belegt');
});

test('eigene Angaben: einfacher Strich, keine Ermahnung', () => {
  for (const t of [kauf({ einstand_quelle: 'eigen', probe: null, korrigiert: ['netto'] }), kauf({ einstand_quelle: 'eigen' }), kauf({ korrigiert: ['datum'] }),
    kauf({}, { korrigiert: ['netto'], probe: null }), kauf({ ohne_beleg: true, probe: null, korrigiert: ['beleg_erwartet'] }),
    kauf({}, {}, { ohne_beleg: true, probe: null, korrigiert: ['beleg_erwartet'] })])
    assert.deepEqual([strich(lage({ tranchen: [t] })).art, strich(lage({ tranchen: [t] })).grund], ['einfach', 'eigen']);
  assert.equal(strich(lage({ tranchen: [kauf({ ohne_beleg: true, probe: null, korrigiert: ['netto'] })] })).grund, 'belegFehlt');
  assert.equal(strich(lage({ tranchen: [kauf({ korrigiert: ['netto'], fx: 'ezb' })] })).art, 'offen');
});

test('Teilmenge höchstens einfach, neutral immer, ohne Käufe nie doppelt', () => {
  assert.deepEqual(kurz(strich(lage({ teilmenge: true }))), ['einfach', null, 0]);
  assert.equal(strich(lage({ teilmenge: true, tranchen: [kauf({ fx: 'ezb' })] })).art, 'offen');
  assert.equal(strich({ umfang: 'neutral', tranchen: [kauf({ einstand: null })] }).art, 'einfach');
  for (const umfang of UMFANG) assert.equal(strich(lage({ umfang, tranchen: [] })).art, 'einfach', umfang);
});

test('fehlende Belege: je Art und jede Buchung einmal, auch wenn sie sich auf mehrere Käufe verteilt', () => {
  const ohne = { ohne_beleg: true, probe: null }, fehlt = (...tranchen) => strich(lage({ tranchen })).fehlt;
  assert.deepEqual(fehlt(kauf({}, {}, ohne)), { kauf: 0, verkauf: 0, zahlung: 1 });
  assert.deepEqual(fehlt(kauf({}, ohne, ohne), kauf({ id: 9, buchung_id: 9 }, ohne, ohne)), { kauf: 0, verkauf: 1, zahlung: 1 });
  // „Es gibt keinen Beleg“ am Kauf vermerkt: Nur die Zahlung bleibt
  assert.deepEqual(fehlt(kauf({ ...ohne, korrigiert: ['beleg_erwartet'] }, {}, ohne)), { kauf: 0, verkauf: 0, zahlung: 1 });
  assert.deepEqual(fehlt(kauf(ohne), kauf({ ...ohne, id: 9 })), { kauf: 2, verkauf: 0, zahlung: 0 });
});

test('der erste Grund in fester Reihenfolge, mit Anzahl, Ort und Hinweis auf weitere', () => {
  const s = strich(lage({ tranchen: [kauf({ fx: 'ezb' }), kauf({ id: 7, isin: B, ohne_beleg: true }), kauf({ id: 8, ohne_beleg: true })], kursstand: { [A]: { veraltet: false }, [B]: { veraltet: false } } }));
  assert.deepEqual([s.grund, s.n, s.mehr, s.wo.id, s.wo.isin], ['belegFehlt', 2, true, 7, B]);
  assert.equal(strich(lage({ tranchen: [kauf({ ohne_beleg: true, probe: null })] })).mehr, false);
});

// Kontoauszüge kommen im Nachhinein: Belegt ist bis zum Ende des letzten; danach zählt, ob jede Buchung selbst belegt ist
const NULL = { rs: [], anfang: 0, netto: 0, gewinn: 0, wert: 0, uebertraege: [], teile: {} }, ZR = { von: '', bis: '2026-12-15' };
const ende = (m = {}) => ({ grund: 'auszug', konto: '…01', von: '2026-12-01', bis: null, ...m });
const fluss = (luecken, m = {}) => ({ stufen: [], guthaben: [], guthaben_vor: [0], vollstaendig: [[null, '2026-11-30']], luecken, vorschlaege: [], ...m });
const konto = (luecken, m = {}, D = {}) => kontozahlen(NULL, { stand: '2026-12-15', tranchen: [{ depot: 'eigen', datum: '2026-01-05' }], ohne_papier: [], kontofluss: { eigen: fluss(luecken, m) }, ...D }, ZR);

test('fehlt nur der nächste Kontoauszug, bleibt der Doppelstrich und nennt das Datum', () => {
  const k = konto([ende()]), s = strich(lage({ konto: k }));
  assert.deepEqual([k.gilt, k.belegtBis], [false, '2026-11-30']);           // die Zahlen selbst bleiben bei der Schätzung
  assert.deepEqual([s.art, s.bis], ['belegt', '2026-11-30']);
  assert.equal(strich(lage()).bis, undefined);                             // der Auszug reicht bis zum Kurstag
  assert.equal(strich(lage({ konto: k, teilmenge: true })).art, 'einfach');
  // mehrere Bankkonten: bis zu dem, das zuerst endet
  assert.equal(konto([ende(), ende({ konto: '…02', von: '2026-11-21' })]).belegtBis, '2026-11-20');
  // ein Kauf kurz vor Monatsende, bezahlt im neuen Monat: Die Zahlung kann erst auf dem nächsten Auszug stehen
  assert.equal(konto([ende(), { grund: 'buchung', konto: null, von: '2026-11-28', bis: '2026-12-05', anzahl: 1 }]).belegtBis, '2026-11-30');
});

test('jede andere Lücke auf dem Bankkonto verhindert den Doppelstrich', () => {
  for (const l of [[ende({ von: '2026-05-01', bis: '2026-05-31' }), ende()], [ende(), { grund: 'buchung', konto: null, von: '2026-11-10', bis: '2026-11-17' }], [ende(), { grund: 'zeile', von: '2026-12-02', bis: '2026-12-02' }],
    [ende({ grund: 'unsicher' })], [ende({ von: null })], [{ grund: 'kein_konto', konto: null, von: null, bis: null }]]) {
    const k = konto(l);
    assert.equal(k.belegtBis, undefined, JSON.stringify(l));
    assert.equal(strich(lage({ konto: k })).grund, 'konto');
  }
});

test('nach dem letzten Kontoauszug: ohne Beleg gestrichelt, mit Grund', () => {
  const s = strich(lage({ konto: konto([ende()]), tranchen: [kauf({}, {}, { ohne_beleg: true, probe: null })] }));
  assert.deepEqual([s.art, s.grund, s.fehlt], ['offen', 'belegFehlt', { kauf: 0, verkauf: 0, zahlung: 1 }]);
  assert.deepEqual(kurz(strich(lage({ konto: konto([ende()], { vorschlaege: [['2026-11-05', 2]] }) }))), ['offen', 'vorlaeufig', 2]);
  // ein Entgelt ohne Papier: davor steht es auf dem Auszug, danach zählt sein eigener Beleg
  const entgelt = m => strich(lage({ konto: konto([ende()], {}, { ohne_papier: [{ buchung_id: 9, depot: 'eigen', datum: '2026-12-03', betrag: -5, ohne_beleg: false, probe: 'ok', ...m }] }) }));
  assert.equal(entgelt().art, 'belegt');
  assert.deepEqual([entgelt({ ohne_beleg: true, probe: null }).grund, entgelt({ ohne_beleg: true, probe: null }).fehlt.zahlung], ['belegFehlt', 1]);
  assert.equal(entgelt({ probe: 'bestaetigt' }).grund, 'probe');
  assert.equal(entgelt({ ohne_beleg: undefined }).grund, 'unbekannt');
  assert.equal(entgelt({ ohne_beleg: true, datum: '2026-11-20' }).art, 'belegt');
});

test('Einzahlungen von Hand: die Zahl gilt, der Strich ist einfach, bis ein Auszug sie bestätigt', () => {
  const gilt = m => konto([], { vollstaendig: [[null, null]], stufen: [['2026-01-02', 100]], ...m });
  assert.deepEqual([gilt().gilt, gilt().vonHand], [true, false]);
  assert.equal(strich(lage({ konto: gilt() })).art, 'belegt');
  const k = gilt({ von_hand: ['2026-01-02'] }), s = strich(lage({ konto: k }));
  assert.deepEqual([k.gilt, k.vonHand, k.netto, s.art, s.grund], [true, true, 100, 'einfach', 'eigen']);
  assert.equal(gilt({ von_hand: ['2026-12-16'] }).vonHand, false);                            // erst nach dem Zeitraum
  assert.equal(strich(lage({ konto: konto([ende()], { von_hand: ['2026-01-02'] }) })).art, 'einfach');
  assert.equal(strich(lage({ konto: k, tranchen: [kauf({ ohne_beleg: true, probe: null })] })).grund, 'belegFehlt');
});
