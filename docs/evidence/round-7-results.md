# Round 7 results: 88 of 100 on one unseen company, below the 95% bar and level with Opus alone

Scored once on 2026-12-08 with code frozen at f7d36bf, as `round-7-protocol.md` set out. The grader
`eval/blind/grade_v2.py` was unchanged (sha256 eb0a44a2...).

## The result in plain words

ClearLedger answers finance questions about a company's books. A new test company, Scioto Valley Coach Lines
(an Ohio charter coach and school bus operator), was built by an author who never saw this code, with 100
questions and answer keys.

| | Total | Plain answers (36) | Caveat answers (43) | Cannot-tell (21) | Code check: caveats fully named |
|---|---|---|---|---|---|
| ClearLedger | **88** | 34 | 35 | 19 | 42 of 43 |
| Opus alone, same database | 88 | 35 | 34 | 19 | 35 of 43 |

The round 7 changes (a code check that a cancelled record a figure leaves out is disclosed, a self-check for
left-out records, and three finance rules) did not lift fresh-data accuracy to 95. ClearLedger tied the
comparison run on the total. It still named every required point more often by the code check (42 of 43
against 35 of 43 caveats), which is the guarantee the design makes.

## Where the 12 misses came from

- **Fuel surcharges billed by hand outside their contract orders (6).** Answers counted only some of the
  unlinked surcharges, or said they were linked, or headlined the wrong total.
- **A second customer record for the same group (1) and a rounding gap read as unexplained (1).**
- **Wrong "paid" or "collected" for one customer (2), a zero sales-tax answer where tax lines are not
  loaded (1), and a complaint named from a payment memo instead of declined (1).**

## Where this leaves ClearLedger

Over five fresh companies (O, P, Q, R, S) ClearLedger scored 444 of 500 (88.8%); Opus alone scored 425 of 500
(85%). Every round fixes the last round's kinds of problem and each new company brings new ones; the 95%
bar on unseen companies was not reached by this design. The honest claim is the guarantee that known
problems inside a figure are always disclosed, not a margin over the plain model.
