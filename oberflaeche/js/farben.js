// Hell oder dunkel, bevor der Browser zum ersten Mal zeichnet: kein Modul, denn die laufen erst danach (thema.js führt den Stand weiter)
try {
  const wahl = { hell: 'light', dunkel: 'dark' }[localStorage.getItem('lotwise.thema')];
  if (wahl) document.documentElement.setAttribute('data-theme', wahl);
} catch (e) { /* ohne Speicher gilt das Gerät */ }
