// Tabellen und Reiterzeilen, die breiter sind als ihr Platz: der rechte Rand blendet ab, solange dort noch etwas folgt (Klasse
// rechts-mehr), bei Reitern auch der linke (links-mehr).
const BREIT = '.tab-scroll, .reiter';
const pruefe = t => { t.classList.toggle('rechts-mehr', t.scrollWidth - t.clientWidth - t.scrollLeft > 2); t.classList.toggle('links-mehr', t.scrollLeft > 2); };
// Der gewählte Reiter steht ganz im Bild, mit einem Stück des nächsten daneben
const insBild = z => { const a = z.matches('.reiter') && z.scrollWidth - z.clientWidth > 2 && z.querySelector('[aria-current=page]'); if (!a) return;
  const r = z.getBoundingClientRect(), k = a.getBoundingClientRect(); z.scrollLeft += k.left < r.left ? k.left - r.left - 44 : k.right > r.right ? k.right - r.right + 44 : 0; };
export function breiteTabellen() { document.querySelectorAll(BREIT).forEach(t => { insBild(t); pruefe(t); }); }
if (typeof document !== 'undefined') document.addEventListener('scroll', e => { if (e.target instanceof Element && e.target.matches(BREIT)) pruefe(e.target); }, true);
export const schmal = () => matchMedia('(max-width: 760px)').matches;
