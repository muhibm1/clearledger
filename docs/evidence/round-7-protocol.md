# Round 7 protocol, written before the test company was authored

Written 2026-12-08. Rounds 5 and 6 scored 177 and 179 of 200 on four unseen companies (O, P, Q, R), below
the project's 95% bar. Those companies are now development data.

## What changed in the code

- A record the books hold as cancelled (or still a draft) that a figure leaves out, dated inside the dates
  the figure covers, is now checked by code (`analyst/ledger.py`, `excluded`). When a verified finding
  names it, the answer must disclose it and give the figure with it restored. Any other such record is
  shown to the reviewer as an optional entry. This closes the largest miss of round 6 (a valid invoice
  cancelled as a "duplicate") and is meant to cover the whole family: a record that is cancelled,
  moved or corrected is either explained or flagged.
- The review step ends with a self-check: every record the figure leaves out (cancelled, draft, reversed,
  moved, corrected) is said to be rightly left out, or the figure is given with it restored.
- Three finance rules: money paid out in error is a debt owed back to us; when the books are wrong in the
  figure itself, the first sentence gives the books figure and the corrected one; the date an invoice was
  sent and the exchange rate Odoo itself used are not held, so the question is declined.

## What will be run

1. One new company, S, built by an author who never saw this code, from `finance-90/round-7/author-brief.md`,
   with 100 questions and frozen keys. One company rather than two, to keep the run small.
2. The code is frozen and pushed before the company is answered; the freeze commit goes in `FREEZE.txt`.
3. The company is answered once by the analyst and once by Opus alone with the same database and loop as
   rounds 4 to 6 (`analyst/eval/plain.py`), graded by `eval/blind/grade_v2.py` unchanged, with the code check.

## What will be reported

The score, whatever it is, with the comparison run beside it. The company is not rerun for a better score.
A run cut off by the usage limit is set aside unread and rerun in full on the same frozen code.
