// Depotauswahl für Formulare, die eine Buchung anlegen. Vorbelegt mit dem Depot der Frage (oder der Buchung); gibt es nur ein
// Depot, bleibt das Feld unsichtbar und der Server nimmt dieses. Ohne Vorgabe bei mehreren Depots: „– bitte wählen –“.
// Zur Wahl stehen immer alle Depots (auch wenn der Server die Frage einem zuordnet, bleibt es änderbar); die in Frage kommenden
// (depots des Prüfpunkts, api_formate 1.5) stehen vorn, hinweis erklärt, warum gewählt werden muss.
// anlegen: gibt es noch gar kein Depot, fragt das Feld nach seinem Namen; der Server legt es mit der Buchung an (depot_neu).
import { el, ersetze } from '../dom.js';
import { depotListe } from '../daten.js';
import { T } from '../texte.js';

export function depotFeld({ vorgabe = null, depots = null, hinweis = null, anlegen = false, beiAenderung = () => {} } = {}) {
  const neu = el('input', { class: 'feld', name: 'depot_neu', maxlength: 80, value: T.depotFeld.neuVorgabe, oninput: () => beiAenderung() });
  const neuKnoten = el('label', { class: 'depotfeld', hidden: true }, el('span', null, T.depotFeld.neu), neu, el('span', { class: 'hilfe' }, T.depotFeld.neuHilfe));
  const sel = el('select', { class: 'feld', name: 'depot', onchange: () => beiAenderung() });
  const knoten = el('label', { class: 'depotfeld', hidden: true }, el('span', null, T.depotFeld.label), sel, hinweis ? el('span', { class: 'hilfe' }, hinweis) : null);
  let einziges = null;
  const bereit = depotListe().then(alle => {
    const vorn = new Set((depots || []).map(d => d.id));
    const liste = [...alle.filter(d => vorn.has(d.id)), ...alle.filter(d => !vorn.has(d.id))];
    const wahl = vorgabe && liste.some(d => d.id === vorgabe) ? vorgabe : liste.length === 1 ? liste[0].id : '';
    if (liste.length === 1) einziges = liste[0].id;
    ersetze(sel, wahl ? null : el('option', { value: '' }, T.depotFeld.bitte), liste.map(d => el('option', { value: d.id, selected: d.id === wahl }, d.name)));
    knoten.hidden = liste.length < 2;
    neuKnoten.hidden = !anlegen || liste.length > 0;
    beiAenderung();
  }).catch(() => { knoten.hidden = true; });
  return { knoten: anlegen ? [knoten, neuKnoten] : knoten, sel, bereit,
    // Zusatz zur Anfrage neben buchung: der Name des ersten Depots, sonst nichts
    zusatz: () => neuKnoten.hidden ? {} : { depot_neu: neu.value.trim() },
    // was fehlt, als Name des Feldes; null, wenn nichts fehlt
    fehltName: () => !neuKnoten.hidden && !neu.value.trim() ? T.depotFeld.neu : !knoten.hidden && !sel.value ? T.depotFeld.label : null,
    // null: nicht gewählt (bei einem Depot oder bekannter Vorgabe ergänzt der Server das Depot selbst)
    wert: () => sel.value || einziges || null,
    fehlt: () => !knoten.hidden && !sel.value || !neuKnoten.hidden && !neu.value.trim() };
}
