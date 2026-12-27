# Changelog

All notable changes to Lotwise. Versions follow [Semantic Versioning](https://semver.org/); the version lives in
`pyproject.toml`.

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
