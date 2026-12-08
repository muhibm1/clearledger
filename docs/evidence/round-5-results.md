# Round 5 results: 177 of 200 on two unseen companies, below the 95% bar

Scored once on 2026-12-08, on code frozen at commit 7bcfd95 before either company was answered, as
`round-5-protocol.md` set out. Grader `eval/blind/grade_v2.py` unchanged (sha256 eb0a44a2...).

## The result in plain words

ClearLedger answers finance questions about a company's books. Two new test companies were built by
authors who never saw this code: O, an Ontario landscaping and snow firm whose books are kept in Canadian
dollars, and P, a Seattle coffee importer. Each came with 100 questions and answer keys.

| Company | ClearLedger | Opus alone with the same database |
|---|---|---|
| O (Canadian dollars) | 85 | 78 |
| P (US dollars) | 92 | 85 |
| Both | **177 of 200 (88.5%)** | 163 of 200 (81.5%) |

ClearLedger beat the plain model by 7 points on each company, but it missed the 95% bar this project
holds itself to. Round 4 scored 192 of 200 on M and N; O and P were harder, and O was the first company
kept in a currency other than US dollars.

## Where the 23 misses came from

- **A right answer left in a caveat (4 on P, 1 on M in development).** The review step found the right
  figure, but the code keeps the drafted figure as the headline and puts the reviewer's figure beside
  it. That rule exists so a correction of the books never replaces what the books say. It also kept a
  misread of the books in place.
- **A record that left a figure (O050).** A contract renamed and moved out of March was flagged by the
  first read of the books, but the caveat ledger only looks at records still inside a figure.
- **A problem the first read never found (4 on O).** Duplicate spring cleanup billing already covered by
  a contract was not found, so nothing could require it.
- **A person billed through a company (5 on O).** The first read found that a developer's executive was
  billed through his company for lawn care at his own home, but answers split the money the wrong way.
- **Tax charged to a foreign customer (2 on O).** The answers found the wrong tax but not that it is owed
  back to the customer.
- **Mixed currencies (O067, P041, P044, P071).** Totals converted to one currency where the key wanted
  each currency kept, or the converted order value given where the deal value was asked.

## What happens next

O and P are now development data. The misses above are fixed in code, and round 6 is scored once on two
new companies built the same way.
