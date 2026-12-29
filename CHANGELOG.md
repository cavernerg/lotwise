# Changelog

All notable changes to Lotwise. Versions follow [Semantic Versioning](https://semver.org/); the version lives in
`pyproject.toml`.

## 0.3.1 – 2026-12-29

Sign-in is more robust. If a reverse proxy is in front of Lotwise, read the entry on `LOTWISE_PROXY` before you update; nobody else has to do anything.

- **Each entry in `LOTWISE_PROXY` now stands for one proxy.** The usual setup, one proxy entered with its address or its Docker network, stays as it
  is. You only have to act if two proxies in a row are covered by the same network entry: give them fixed addresses and enter both, separated by a
  comma. Otherwise all visitors count as one at sign-in. Also check that the setting contains no network that visitors come from. `docs/anmeldung.md`
  has a new section on entering it correctly.
- Lotwise now also recognises the visitor when the proxy writes the address with a port or an IPv4 address in IPv6 notation (`::ffff:192.0.2.1`).
  Before, all visitors of such a proxy could count as one at sign-in.
- Lotwise reads its cookies more strictly. Everybody stays signed in.
- The guide now says correctly how long you may have to wait at sign-in while somebody at the same address keeps guessing passwords, and what helps.

## 0.3.0 – 2026-12-29

All pages have a new look, the new page „Charts“ compares your securities with each other and with an index, and „Bankkonto“ has become „Konten“ with
a search that finds far more. Sign-in, reading PDFs and large imports are safer and no longer hold up other users. To update, run
`docker compose pull` and `docker compose up -d`; if you pinned a version with `LOTWISE_IMAGE`, raise it first. Your data is not converted and no
setting has to change. New is one anonymous request a day to GitHub, which you can switch off (see „New versions“); if you use your own scripts with
the AI access, read „Access for AI programs“ below.

**Charts**

- **New page „Charts“** in the menu, right after „Papiere“, for tablets and computers; a phone only shows a note there. The number keys follow the
  menu: 3 opens „Charts“, and the pages after it moved up by one, up to 7 for „Einstellungen“.
- Tab „Depot“: your gain next to the index, each calendar year with its statement, the drawdown from the peak, and the share of each security. Times
  in which you held nothing have no drawdown.
- Tab „Vergleich“: up to 50 lines in one chart, one per security, purchase, country, industry or region, as return or as gain in euros. The list
  beside it names the same figures as „Papiere“. Select a line to see your purchases and sales on it and what the same money would have made in the
  index. Where a purchase is older than the prices of the index, a link next to the note selects the longest period in which every purchase can be
  compared.
- You also get there from the overview („Verlauf ansehen“, „Jahr für Jahr“) and with „Im Vergleich ansehen“ from „Papiere“, the page of a security and
  a single purchase. On a computer the return of each year moved from the explanation on the overview to „Charts“; with a search or filter, and on a
  phone, it is still there.

**New look**

- Every page, from the sign-in to „Hilfe“, now shows its content in white tiles on a tinted background, light and dark. Apart from what is listed
  here, everything works as before. Amounts are never split from their currency sign, and with the fonts of Windows „Papiere“ shows all columns
  without sideways scrolling from a window width of 1181 pixels.
- The overview starts with the portfolio value and the key figures, now including „Investiertes Kapital“, with the notes on the figures next to them.
  Below come the history chart, the calculation across the full width, „Gewinn je Papier“ beside the new tile „Zuletzt eingegangen“ with your latest
  dividend and interest payments, and „Dividenden und Zinsen je Jahr“ beside „Aufteilung nach“.
- The page of a security has one tile each for today's figures, the price chart, purchases, splits, sales and distributions. A purchase still opens
  inside its table.
- On a phone, the tiles of the overview, of „Dividenden & Zinsen“ and of the page of a security fold up. Most start collapsed and show their most
  important figure; something missing stays visible. Lotwise remembers per device what you have opened, and printing shows every tile.

**„Konten“, search and filters**

- The page „Bankkonto“ is now called „Konten“. Bookmarks keep working.
- Its search now also finds your notes, the security (name, ISIN, WKN), the file name of the receipt, amounts such as „12,50“ and days such as
  „03.11.2025“, „3.11.“, „11.2025“ or „2025“. The search field also stands under „Monate“: start typing there and you see the matching transactions as
  a list; the back button returns to the months, and × removes the search.
- A bank transaction with a receipt, for example a purchase or a dividend, now has a link „Beleg ansehen“ that opens it directly. A row shows at most
  two actions; the others are under „Mehr“.
- The search for receipts now also finds ISIN and WKN, every security on a receipt, receipt and order numbers, and amounts.
- „Papiere“ can be filtered by region.

**New versions**

- **Lotwise now looks once a day at GitHub (`ghcr.io`) whether there is a newer version** and shows a quiet line „Version … verfügbar“ at the bottom
  of the menu, on a phone under „Mehr“. It leads to what is new and how to update, and can be hidden for that version on each device. The request is
  anonymous: no account, no identifier, not your version; GitHub sees the internet address of your server. **To switch it off:** as an administrator
  under „Einstellungen“ → „Über Lotwise“, „Nach neuen Versionen sehen“, or for the whole server with `LOTWISE_VERSIONSPRUEFUNG=aus` in `.env`.

**Signing in and out**

- Signing in no longer makes you wait for the mistakes of others: if somebody at the same address (office, mobile network, proxy) enters many wrong
  passwords for other names, you wait at most a few seconds instead of up to 15 minutes. After a correct sign-in the next one is not slowed down
  either, and the waiting time wears off within hours instead of a day. Guessing the password of an account is no faster than before. Somebody who
  keeps trying new names from one address is slowed down to one attempt every five minutes after a while. If the clock of the server was ahead and is
  set back, nobody waits longer than usual.
- Starting a sign-in through single sign-on or opening an invitation is never blocked because others started one and did not finish it.
- If a reverse proxy is in front and `LOTWISE_PROXY` does not name it, administrators now see a notice under „Nutzer verwalten“. The guide
  `docs/anmeldung.md` explains what to do when everybody has to wait at sign-in.
- After signing out, this browser no longer shows anything of your portfolio: neither with „Zurück“ nor in another open tab. If your session ended
  elsewhere, for example because you changed the password, a tab goes to the sign-in when you return to it and afterwards back to the same page. If
  the server does not confirm that you signed out, Lotwise now says so instead of showing the sign-in page.
- An upload, an import or an unsaved entry that is still open in a tab survives signing out: the tab hides everything about your portfolio and says
  what to do. Sign in again in a new tab, come back, and it continues. An upload or import also survives a session that has ended.
- New invitation links keep their code out of server logs. Links you have already sent keep working.
- Exports and other downloads start only from Lotwise itself, from a bookmark or from a typed address, no longer from a link on another website.

**Receipts, imports and large files**

- Reading PDFs is stricter and better sealed off. Lotwise now looks for active content everywhere in a file and does not store a file it cannot check;
  your statements are read as before. If reading a file fails, you get a clear answer and the next file is not held up. The process that reads PDFs
  may do even less on the server; if the system lacks what this needs, the log says so at the start and administrators see it under „Über Lotwise“.
- Lotwise stays available for everyone while large files are uploaded or imported. Reading receipts, drawing page previews and importing large files
  share the memory of the container by fixed rules, so the server no longer restarts because it runs out of memory, and the receipts of other accounts
  are read in between.
- Files in the watched folder are read one at a time. If you replace a file there while Lotwise is reading it, the new one is read next, and a receipt
  that could not be checked only because the server was busy is tried again. „Belege“ tells you when files from that folder were not read. When the
  disk is full, failed attempts no longer leave pieces of files behind.
- If you close the page while receipts are still being read, Lotwise stops reading and saves nothing of that upload. Upload the files again to
  continue; receipts that are already there are recognised.
- An import leads to at most 30,000 entries per account; a full export may contain up to 50,000. A full export that unpacks to an unusually large size
  is rejected, and a damaged file in it is named. When you import „belege.zip“ afterwards, every file is now checked like an upload and the result
  says how many receipts still lack their file.
- The price symbol of a security accepts only characters that real symbols have.

**Access for AI programs (MCP)**

- Names, notes, reasons and other free text now arrive marked as content (`inhalt_aus_dokument`), as text from receipts already did. **If you use your
  own scripts with the AI access, read the text from that field.** What an error message or a hint quotes from your data or files stands separately
  under `zitate`.
- Many large import files at the same time no longer hold up the other users; the AI program is told to try again in a minute.

**Corrections**

- „Gewinn“ on the overview is right again after you remove a filter that matched every purchase: taxes and fees without a security were missing.
- On the page of a security, the total under „Ausschüttungen“ now adds up only what was paid out, the same figure as under „Dividenden & Zinsen“.
  Taxes without a payment and securities received instead of money are named beside it.
- A purchase no longer says „Beleg fehlt“ when only the receipt of its sale is missing. The list of purchases now says „Beleg zum Verkauf fehlt“, and
  nothing if you have noted that there is none.
- The numbers beside a chart are never rounded more coarsely than the distance between them: „13 Tsd. €“ no longer stands where 12,500 € is.
- On 29 February, the periods of 12 months, 3 years and 5 years begin on 1 March instead of on a day that does not exist.
- What you have opened on a page, for example „Hinweise zu den Zahlen“ or „Einzelheiten“, stays open when you turn the phone, resize the window or
  save something.
- A bookmark with a part that is cut off or unknown opens the page without that part instead of staying at „Die Zahlen werden geladen“.
- The search for a security when you enter a purchase now finds names with capital umlauts such as „Österreich“, also when you type „oesterreich“, and
  files uploaded from a Mac are found by names with umlauts. „Belege“ no longer finds receipts under the name of a new security whose exchange you
  have cancelled.
- „Konten“: „Weniger zeigen“ under the list of transactions shortens the list again, and „Kauf vom …“ also appears when your depot finishes loading
  after the list.
- A receipt page that takes too long to draw reports this at once the next time instead of trying again. A page too large to draw now shows a preview,
  and a large scan no longer appears as an empty page.
- Names of securities, portfolios and rules appear in notifications exactly as they are written, also in mail, Telegram, Slack and Discord.

## 0.2.1 – 2026-12-26

First version with a ready-made image: the build of 0.2.0 stopped at a test, so no image of it was published. Nothing changes in your data or in any
figure.

- On a phone, Lotwise now also fits with the wider fonts of Linux and other devices: words above the large value stay tappable, the buttons for the
  period are no longer cut off, buttons in a dialog no longer overlap, and long words no longer break in the middle.
- Links inside a sentence are easier to tap on a phone.
- After a jump to another page, an explanation no longer opens by itself just because the resting mouse happens to be above a word. It covered the
  buttons below, for example „Zurücknehmen“. It opens as soon as the mouse moves there.
- An explanation you are reading stays open when the page refreshes in the background, and a tall one no longer closes on the click that opened it.
- An explanation you closed with Esc stays closed when the page refreshes in the background.
- AI access: a dry run („probe“) waits until Lotwise has finished deciding receipts in the background, so it announces what the real step will do. If
  that takes longer, the answer says that the result may differ.

## 0.2.0 – 2026-12-26

First public version. The user interface is in German.

**Portfolio**

- Return of every single purchase, since you bought it and per year, with its share of dividends, fees and taxes. Filter by security, year or
  portfolio, or combine purchases. A purchase opens right in the table of its security and shows as a calculation what it has brought.
- The overview shows what the portfolio is worth and, line by line, how that value comes about. The line under a total says how reliable it is: double
  if every entry has its receipt, single if you entered a value yourself, dashed if something is missing or estimated.
- Comparison with an index, value over time, allocation, dividends and interest before and after deductions.
- Splits, spin-offs, rights, stock dividends, exchanges, returns of capital, redemptions and transfers between your own portfolios. A transfer keeps
  purchase price and purchase date.
- Securities whose purchase price is missing count in the portfolio value; every figure calculated without them says so.

**Receipts**

- Reads PDF statements of Deutsche Bank: trade confirmations, income, account statements, holdings reports and tax documents. Upload them in the browser or put
  them into an inbox folder.
- The same receipt twice, a receipt for a purchase entered by hand, the same purchase in an import file: Lotwise recognises them. What is not
  certain becomes a question. It shows what the source says, what is entered in Lotwise, and answers that name their result
  („12.09.2023 nehmen“, „Kauf von 10 Stück am 12.03.2026 eintragen“). An estimate is marked „geschätzt“ and never the highlighted answer.
- „Rückgängig“ after an answer brings back the state before it. Every step that cannot be undone, or only in part, asks first and says what is lost.
- Comparison with the holdings reports of your bank, with a question for every difference.
- A large first upload settles: Lotwise retries a waiting receipt only a limited number of times, and what is still unclear stays a question.
- If you move a portfolio or account number to another portfolio, cancellations, subscription rights and account lines you assigned move along with
  the new entries. If that is not possible, the preview names what stands in the way.

**Done without asking**

- What follows for certain from your receipts needs no answer: Lotwise creates the first portfolio, assigns a bank account whose trade confirmations
  name only one portfolio, and creates securities that come with ISIN and name. They are marked „ungeprüft“ until you have looked through them; a
  duplicate can be merged with the right security and separated again.
- It books a split when the holdings reports before and after confirm it exactly, and tax charges, knock-outs and cash settlements of fractions from the
  account statement when everything about them is clear. A confirmation that arrives later replaces such an entry.
- It does not ask for a receipt that is already uploaded and only waits for another answer.
- „Belege → Von selbst getan“ lists all of it with the reason and „Zurücknehmen“, for a security „Papier zusammenführen“. What you
  have taken back, and a portfolio or account number you have once ignored, is never decided without you again.

**Other ways in and out**

- Purchases, sales, income, deposits and withdrawals by hand. A later receipt or account statement confirms the entry instead of counting it twice.
- CSV import from Lotwise's own format, Portfolio Performance and Wealthfolio, with a preview before anything is entered.
- Exports for Portfolio Performance and Wealthfolio, as Lotwise CSV, as a full backup and all receipts as ZIP. The full backup can be restored into an
  empty account at any time, including your answers and corrections.

**Bank accounts**

- Every line of the uploaded account statements is searchable, with purpose, counterparty, types and your own rules; missing statements are named month by month.
  The overview uses the real deposits and withdrawals when no statement is missing, otherwise it says what is missing. Details: `docs/kontobewegungen.md`.
- **The database, all backups and the full export contain these texts in plain text:** keep them encrypted and accessible to the operator only.

**Prices**

- Daily prices from Yahoo Finance and exchange rates from the European Central Bank. An outdated price is marked; you can enter prices by hand.
- Delayed prices during trading hours for price rules, from the files of Deutsche Börse. Off until an administrator accepts the terms and an account
  switches it on. `LOTWISE_KURSE_TAG=aus` forbids it.

**Notifications**

- New receipts and questions, price marks, daily changes, income, gain, drawdowns, stale prices, failed backups and a monthly or quarterly review through
  Pushover, ntfy, Gotify, Telegram, mail or any Apprise address. You choose per channel how much a message reveals. Quiet hours, bundling and a daily
  limit. Own servers only from a list kept by an administrator. Details: `docs/meldungen.md`.

**Access for AI programs (MCP)**

- With a key from „Einstellungen → MCP“ an AI program can read the portfolio and, if allowed, make changes with dry run, way back and log. Steps
  without a way back need a separate right. Amounts can be hidden per key; private payment texts and full account numbers never leave. Eight working guides come
  with it. Closed until you create a key; `LOTWISE_KI=aus` removes it from the server. Details: `docs/ki-zugang.md`.
- After an upload the answer names what Lotwise did without asking and how to take it back. Only a key with the right for steps without a way back can take back
  the assignment of a portfolio or account, ignore such a number or reopen an ignored one.

**Operation**

- One container for amd64 and arm64 (`ghcr.io/cavernerg/lotwise`), without root and with a read-only file system. All settings go into `.env`. Needs Docker Compose 2.24 or newer.
- Accounts with password, optional single sign-on (OIDC), one separate database per account.
- Nightly backups of the databases inside the volume, a copy before every conversion, and a command to go back to one of them.
- With an https address Lotwise sends `Strict-Transport-Security` for this host name; `LOTWISE_HSTS=aus` switches it off. Behind a reverse proxy, allow at least 100
  simultaneous requests per address. Details: `docs/anmeldung.md`.
- Light and dark view, for computer and phone, usable with the keyboard alone.
