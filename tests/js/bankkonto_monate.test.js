// Bankkonto, Monate: je Währung ein Abschnitt, nie gemischt; ein Monat ohne Kontoauszug steht als eigene Zeile da. Nur erfundene Daten.
import test from 'node:test';
import assert from 'node:assert/strict';
import './helfer.js';
import { fehlMonate, frageMonate, monatsAbschnitte } from '../../oberflaeche/js/ansichten/umsaetze.js';

const konto = (id, waehrung, luecken) => ({ id, waehrung, luecken });

test('eine Lücke im Kontostand zählt ohne ihre Randtage, ein unsicherer Auszug mit', () => {
  const m = fehlMonate([konto('konto:1', 'EUR', [{ art: 'saldo', von: '2025-02-28', bis: '2025-04-01' }, { art: 'unsicher', von: '2025-06-01', bis: '2025-07-31' }])], []);
  assert.deepEqual([...m.get('EUR')].sort(), ['2025-03', '2025-06', '2025-07']);
});

test('eine Lücke über den Jahreswechsel nennt jeden Monat', () => {
  const m = fehlMonate([konto('konto:1', 'EUR', [{ art: 'saldo', von: '2024-10-31', bis: '2025-02-01' }])], []);
  assert.deepEqual([...m.get('EUR')].sort(), ['2024-11', '2024-12', '2025-01']);
});

test('ein nicht erfasster Auszug zählt zur Währung seines Kontos; ohne Währung nur, wenn es bloß eine gibt', () => {
  const eur = konto('konto:1', 'EUR', []), usd = konto('konto:2', 'USD', []);
  const x = { von: '2026-04-01', bis: '2026-04-30', waehrung: null, bankkonto: 'konto:2' };
  assert.deepEqual([...fehlMonate([eur, usd], [x])], [['USD', new Set(['2026-04'])]]);
  assert.deepEqual([...fehlMonate([eur, usd], [{ ...x, bankkonto: null }])], []);
  assert.deepEqual([...fehlMonate([eur], [{ ...x, bankkonto: null }])], [['EUR', new Set(['2026-04'])]]);
  assert.deepEqual([...fehlMonate([eur], [{ ...x, von: null, bis: null }])], []);
});

test('Euro zuerst, dann nach Zahl der Bewegungen; Summen je Währung; fehlende Monate an ihrer Stelle', () => {
  const z = (monat, waehrung, ein, aus, anzahl) => ({ monat, waehrung, ein, aus, summe: ein + aus, anzahl });
  const a = monatsAbschnitte([z('2025-03', 'CHF', 1, 0, 1), z('2025-03', 'USD', 5, -2, 9), z('2025-03', 'EUR', 10, -4, 2), z('2025-01', 'EUR', 0, -3, 1)],
    new Map([['EUR', new Set(['2025-02', '2025-03'])]]));
  assert.deepEqual(a.map(x => x.waehrung), ['EUR', 'USD', 'CHF']);
  assert.deepEqual(a[0].zeilen.map(x => [x.monat, x.anzahl, !!x.fehlt]), [['2025-03', 2, true], ['2025-02', 0, true], ['2025-01', 1, false]]);
  assert.deepEqual([a[0].ein, a[0].aus, a[0].summe, a[0].anzahl, a[0].groesster], [10, -7, 3, 3, 10]);
});

test('ein Monat, zu dessen Auszug nur eine Frage offen ist, fehlt nicht; fehlt daneben etwas, bleibt er fehlend', () => {
  const eur = konto('konto:1', 'EUR', [{ art: 'saldo', von: '2025-04-30', bis: '2025-06-01' }]), x = { bankkonto: 'konto:1', waehrung: 'EUR' };
  const m = frageMonate([eur], [{ ...x, von: '2026-04-01', bis: '2026-04-30', frage: 7 }, { ...x, von: '2025-05-01', bis: '2025-05-31', frage: 8 }, { ...x, von: '2026-03-01', bis: '2026-03-31', frage: null }]);
  assert.deepEqual([...m.alle], [['2026-04', 7]]);
  assert.deepEqual([...m.je], [['EUR|2026-04', 7]]);
});
