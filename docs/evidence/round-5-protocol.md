# Round 5 protocol, written before the test companies were scored

Written 2026-12-08, while companies O and P were being authored and before anyone working on this code
read their questions or keys. It fixes what will be run and what will be reported, so the result cannot
be shaped after the fact.

## What is being tested

Round 4 scored 192 of 200 on companies M and N (M 95, N 97), against 183 for the comparison run. The
eight misses were studied on M and N, which are now development data like K and L. Round 5 closes them
in code:

- The loader re-reads a record when a link Odoo computes changes without the record's own date moving
  (a payment matched to invoices weeks after it was saved kept its old, empty link).
- A contact on another company's mail domain is not folded into the wrong customer.
- The caveat ledger also requires a finding when a questioned payment lowered an open figure, when a
  finding is about a party rather than a record (a sanctions match, an impostor, the client's own
  company), and when a deal's invoices or payments carry one. It quotes the books' own words when the
  answer did not, and gives the figure with and without each required correction.
- The books' own currency is read from the books. Every amount text the models read follows it, for
  the analyst and the comparison run alike. (Company O keeps its books in Canadian dollars; every
  earlier company kept them in US dollars, so this was never exercised before.)

## What will be run

1. Development used companies K, L, M and N only.
2. Two new companies, O (an Ontario landscaping and snow firm) and P (a Seattle coffee importer), were
   built by separate authors who never saw this code, each other's work or earlier companies' keys,
   from the brief in `finance-90/round-5/author-brief.md`. Each brings new kinds of mess, 100 questions
   and frozen keys, and was loaded after each phase of its build.
3. The code is frozen and pushed before either company is answered. The freeze commit is written to
   `FREEZE.txt` in each company's runs folder before its first run.
4. With the frozen code, each company gets one more scheduled load (so the warehouse is built by the
   frozen loader and dbt), then the onboarding pass, then is answered once by two runs:
   - the analyst, as frozen;
   - Opus with read-only SQL on the same warehouse and the same loop as round 4
     (`analyst/eval/plain.py`), with the same currency note the analyst gets.
5. Both runs are graded by the same grader as rounds 3 and 4 (`eval/blind/grade_v2.py`, unchanged).
   The code check (`eval/blind/check_refs.py`) is reported beside it.

## What will be reported

The pooled score over O and P, 200 questions, whatever it is, with both companies' scores and the
comparison run beside them. No company is rerun for a better score. A run cut off by the usage limit is
set aside unread and rerun in full on the same frozen code.
