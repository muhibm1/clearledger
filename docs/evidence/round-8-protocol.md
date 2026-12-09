# Round 8 protocol, written before the test company was answered

Written 2026-12-08. Five unseen companies (O to S) scored 444 of 500 (88.8%) against Opus alone at 425 of 500,
below the project's 95% bar. Round 7's company S showed why more one-off fixes do not help: six of its twelve
misses came from one kind of record, month-end fuel surcharges keyed by hand, which each new company would
show in some new shape. S is development data now.

## The plain-language idea

An accounting system normally ties every invoice to the sales order it bills. When someone types an invoice by
hand, it can name the order in its text without the order listing it. The order's own totals then leave the
invoice out, while every customer or company total counts it, and the two numbers disagree without any
warning. Rather than teach the analyst about fuel surcharges, the platform now checks every invoice against
its source and reports every one that is not on its order's list, whatever the charge is called.

## What changed in the code

- `int_invoices.order_link` says, for every invoice, whether the order lists it (`listed`) or only its origin
  text names the order (`origin`). `deal_to_cash` splits what an order was invoiced into the listed part and
  the origin-only part, with a remainder on each basis.
- `data_issues.billed_outside_order_list`: one row per customer, order and kind of charge (first two words of
  the reference with dates and numbers stripped), with the invoices, their total and the order's own listed
  total. `data_issues.invoice_differs_by_rounding`: an order and its invoices that differ by under one unit of
  currency are a rounding or keying slip, not over-billing.
- `analyst/ledger.py`: these two detector rows read structural facts straight from the books' own links, so
  they are treated like verified findings: an answer whose figure holds their records must disclose them, and
  code adds them if the reviewer leaves them out.
- Finance rules: what has been invoiced against an order is the order's listed invoices, with origin-only
  invoices given separately and never called linked; a topic with no record (complaints, satisfaction) is
  declined even when one memo mentions it. `not_loaded` gains complaints and service quality.

## Development check (company S, now development data)

A 34-question subset (the 12 misses of round 7 plus 22 questions answered correctly then): 28 right before
the change, 31 right after. Left: one question whose key looks inconsistent (collected above billed), the
lookalike event-named customer, and a zero tax answer where tax lines are not loaded. Unit tests: the same
10 environment failures before and after the change (a missing library in this container), nothing new.

## What will be run

1. Company T, an HVAC and refrigeration contractor, built by an author who never saw this code, from
   `finance-90/round-8/author-brief.md`, with 100 questions and frozen keys (hashes in its README).
2. The code is frozen and pushed before T is answered; the freeze commit goes in `FREEZE.txt`.
3. T is answered once by the analyst and once by Opus alone with the same database and loop as rounds 4 to 7,
   graded by `eval/blind/grade_v2.py` unchanged, with the code check.

Disclosure: while it built T the author saw that the repository had uncommitted changes; it read none of them.
No change is made after the freeze.

## What will be reported

The score, whatever it is, with the comparison run beside it. T is not rerun for a better score. A run cut off
by the usage limit is set aside unread and rerun in full on the same frozen code.
