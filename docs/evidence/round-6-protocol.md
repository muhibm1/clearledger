# Round 6 protocol, written before the test companies were scored

Written 2026-12-08, while companies Q and R were being authored. It fixes what will be run and what will be
reported, so the result cannot be shaped after the fact.

## What is being tested

Round 5 scored 177 of 200 on companies O and P (`round-5-results.md`), below the project's 95% bar,
against 163 for the comparison run. O and P are now development data with K, L, M and N. Round 6
closes their misses in code:

- When the review step finds that the draft misread the books (the wrong record, an amount labelled with
  the wrong currency, part of the question left out), its reply replaces the draft, but only when code
  finds every figure of the reply in rows the books returned. A correction of the books themselves still
  goes beside the books figure, never in its place.
- A record whose date was moved, after it was saved, out of the dates a figure covers must be disclosed
  in that figure's answer (the books' change history shows the move).
- The first read of the books also sees invoices billed beside a contract the same customer holds, so
  work billed twice can be found. Renamed deals now show in the change history.
- Three finance rules: a person billed for their own work is the debtor even when filed under a company;
  tax wrongly charged is owed back; a total over several currencies gives each currency's own total first.

## A disclosure about company R

The brief asked each author to end with a one-line description of each planted problem. Company R's
author did so at 07:58 UTC. The fixes above were committed before that, at 7afd05e (pushed 07:59 UTC,
the working tree unchanged since the R report arrived). Any change after 7afd05e is made only for a miss
on companies K to P, and each is listed in the results with the development miss it closes. Company Q's
author was asked to give no descriptions, and its questions and keys for both companies stay unread.

## What will be run

1. Two new companies, Q (a Leeds sign and print maker whose books are kept in British pounds) and R (an
   Austin commercial solar installer), built by separate authors who never saw this code, from
   `finance-90/round-6/author-brief.md`, each with 100 questions and frozen keys.
2. The code is frozen and pushed before either company is answered. The freeze commit is written to
   `FREEZE.txt` in each company's runs folder before its first run.
3. With the frozen code, each company gets one more scheduled load, then the onboarding pass, then is
   answered once by the analyst and once by Opus alone with the same database and loop as rounds 4 and 5
   (`analyst/eval/plain.py`).
4. Both runs are graded by `eval/blind/grade_v2.py`, unchanged (sha256 eb0a44a2...), with the code check
   (`eval/blind/check_refs.py`) beside it.

## What will be reported

The pooled score over Q and R, 200 questions, whatever it is, with both companies' scores and the
comparison run beside them. No company is rerun for a better score. A run cut off by the usage limit is
set aside unread and rerun in full on the same frozen code.
