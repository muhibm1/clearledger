# Round 8 results: 94 of 100 on one unseen company, one point under the 95% bar

Scored once on 2026-12-09 with code frozen at fcc1da4, as `round-8-protocol.md` set out. The grader
`eval/blind/grade_v2.py` was unchanged.

## The result in plain words

ClearLedger answers finance questions about a company's books. A new test company, Polaris Mechanical &
Refrigeration (an Atlanta heating, cooling and refrigeration contractor), was built by an author who never saw
this code, with 100 questions and answer keys.

| | Total | Plain answers (36) | Caveat answers (43) | Cannot-tell (21) | Code check: caveats fully named |
|---|---|---|---|---|---|
| ClearLedger | **94** | 36 | 37 | 21 | 41 of 43 |
| Opus alone, same database | 87 | 36 | 31 | 20 | 34 of 43 |

This is the best fresh-company score so far (earlier fresh companies: 85, 92, 90, 89, 88) and seven points
above Opus alone, but it is one point short of the 95 bar. It is one company, so it is a single draw, and the
gap to the comparison run (7) matches the largest of the earlier gaps (0 to 7).

## What the change did and did not do

The new check (every invoice compared with its order's own list, outside ones must be disclosed) was built
after company S, where hand-keyed fuel surcharges caused six misses. On development company S, a 34-question
subset went from 28 to 31 right. Company T has no such records, so the check could not help it; its score
rests on the rest of the system. The six misses are all new kinds of mess:

- Equipment billed on a labour-only job (T046): the answer gave the balance and said to confirm, but did not say
  the 72,600.00 invoice is probably not owed.
- A customer declined for credit and still invoiced on terms (T062, T064): one of four later invoices named,
  and no advice to escalate rather than send a routine reminder.
- A building whose agreement moved to a new manager (T073, T074): the 10,950.00 sitting under the old manager
  was not said to belong to the new one.
- A payment that paid an invoice already paid (T075): called unapplied cash, not money owed back.

## Where this leaves ClearLedger

Over six fresh companies (O to T) ClearLedger scored 538 of 600 (89.7%) against Opus alone at 512 of 600
(85.3%). The honest claim stays the guarantee that known problems inside a figure are disclosed, plus a
consistent lead over the plain model; the 95 bar was missed on this draw by one point.
