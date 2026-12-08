# Round 6 results: 179 of 200 on two unseen companies, below the 95% bar

Scored once on 2026-12-08 with code frozen at b82d2f2 before either company was answered, as
`round-6-protocol.md` set out. The grader `eval/blind/grade_v2.py` was unchanged (sha256 eb0a44a2...).

## The result in plain words

ClearLedger answers finance questions about a company's books. Two new test companies were built by
authors who never saw this code:

- Q, Kirkgate Signs & Print, a Leeds sign maker that keeps its books in British pounds.
- R, Balcones Solar & Storage, an Austin solar installer.

Each came with 100 questions and answer keys.

| Company | ClearLedger | Opus alone with the same database |
|---|---|---|
| Q (British pounds) | 90 | 86 |
| R (US dollars) | 89 | 88 |
| Both | **179 of 200 (89.5%)** | 174 of 200 (87.0%) |

In development, the same code scored 99 on M, 99 on N, 95 on O and 95 on P. That is 388 of 400. On fresh
companies it scored 89.5%. It again beat the plain model, this time by 5 points, but it missed the 95% bar
again. The gap between development and fresh data is the real finding. Each round fixes the last round's
kinds of problem, and each new company brings kinds nobody tuned for.

## Where the 21 misses came from

- **A record outside the figure that should count (6 on R).** A valid invoice was cancelled by mistake
  as a "duplicate", so every figure that leaves it out is short. The first read of the books flagged it.
  The ledger only requires a caveat for records inside a figure, or records moved out of it by a change
  of date. A cancelled record is neither.
- **The corrected figure kept beside the books figure (3).** When the books themselves are wrong, the
  code keeps the books figure as the headline by design. The key wanted the corrected one.
- **Money paid out in error, and who owes it back (4).** A refund paid to the wrong party, or on a
  deposit that was never received, was described but not called a debt to recover.
- **A question the books cannot answer, answered (2 on Q).** An invoice's send date and Odoo's own
  exchange rate were inferred, not declined.
- **Single misses (6).** A deposit keyed as a credit note, a misdated invoice, a VAT remainder left in
  euros, a partly listed answer, a combined figure without all exclusions, and an order that would
  over-bill.

## Where this leaves ClearLedger

Over four fresh companies in rounds 5 and 6 (O, P, Q, R), ClearLedger scored 356 of 400 (89%). Opus
alone scored 337 of 400 (84%). The code guarantees hold on every company: known problems inside a figure
are always disclosed, and the headline figure is always the books' own. The 95% bar on unseen companies
was not reached. By the owner's instruction on 2026-12-08, no further rounds are run for now.
