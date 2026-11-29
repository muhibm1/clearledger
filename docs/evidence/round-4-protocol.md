# Round 4 protocol, written before the test companies existed

Written 2026-11-29, before companies M and N were authored. It fixes what will be run and what will be
reported, so the result cannot be shaped after the fact.

## What is being tested

After round 3 (companies J, K and L: 267 of 300), the misses were studied. Most were one thing: the
onboarding pass had already found the problem in the books, and the model then left it out of an
answer whose figure contained it. Round 4 moves that job from the model to code.

- Code works out the exact records behind each figure.
- Code joins those records to every verified finding and adds any finding the model's wording left out.
- The headline figure is locked to what the books say. Corrections sit beside it, never in its place.
- The first read of the books also gets the history of each record (what changed after it was first
  saved) and a sweep of unusual flag values tied to open money.

## What will be run

1. Development uses companies K and L only. Both were scored in round 3 and are no longer unseen.
2. Two new companies, M and N, are built by separate authors who never see this code or each other's
   work. Each brings 12 kinds of mess that no earlier company had, 100 questions and frozen keys.
   The platform is loaded after each phase of a company's build, as a platform on a schedule would
   be, so the warehouse holds the earlier versions of records that were changed later. Earlier rounds
   loaded once at the end. Both runs below read the same warehouse, history included. (Added
   2026-11-29, while M and N were still being authored and before any question was read.)
3. The code is frozen and pushed before either company's questions are read by anyone working on it.
4. Each company is answered once by two runs:
   - the analyst, as frozen;
   - Opus, the strongest model the analyst uses, with read-only SQL on the same warehouse and a loop
     of lookups (`analyst/eval/plain.py`). For this round the comparison run is given more than in
     round 3: every schema the analyst may read, no limit on the length of its caveats, twelve lookups
     instead of ten, and an instruction to re-check its draft against the records before answering.
5. Both runs are graded by the same grader as round 3 (`eval/blind/grade_v2.py`, unchanged: three
   votes, the whole answer read, the run hidden). The code check (`eval/blind/check_refs.py`) is
   reported beside it.

## What will be reported

The pooled score over M and N, 200 questions, whatever it is, with both companies' scores and the
comparison run beside them. No company is rerun for a better score. A run cut off by the usage limit
is set aside unread and rerun in full on the same frozen code, as in earlier rounds.
