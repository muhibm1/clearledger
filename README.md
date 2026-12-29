# ClearLedger, finance data platform

[![ci](https://github.com/muhibm1/clearledger/actions/workflows/ci.yml/badge.svg)](https://github.com/muhibm1/clearledger/actions/workflows/ci.yml)

**Gets a company's sales and accounting data out of its ERP, makes it trustworthy, and traces every finance number back to the records behind it.**

A company runs on Odoo, an open-source ERP (enterprise resource planning: the system that holds orders, invoices and the books) with a CRM built in (the system that tracks customers and deals). Finance wants three answers: what each customer was billed and has paid, who is late and by how much, and whether every deal sales won actually turned into cash. This project answers them, and can show its work for any number. Ask why Northwind Logistics owes $26,835.00, and you get the three invoices and two payments behind it, with their Odoo ids and the exact version of each, plus the note that Northwind exists twice in Odoo and was merged ([example](docs/examples/trace-northwind.txt)).

**Who it is for.** A finance team that wants answers from its own books without writing SQL, and cannot afford a confident wrong number. The safeguards are enforced by code, not by asking a model to behave. Every question runs under a database login that can only read. Every record an answer cites is checked to exist. Any number can be expanded into the records that add up to it. And the problems in the books are searched for before anyone asks a question, so an answer can say what is wrong behind its figure.

**Headline result.** On two companies it had never seen, the ClearLedger analyst got **192 of 200** finance questions right (96%). Each company was built by a separate author who planted twelve kinds of mess in its books that no earlier test company had. The code was frozen first, the test plan was written down before the companies existed, and each company was scored once: 95 and 97. Plain questions were right 72 of 72 times, and 42 of 42 times it correctly said the books do not hold the answer. The hardest kind is a figure that is right as booked but misleading, where a careful analyst must also say what is wrong behind it: 78 of 86.

The comparison is Opus, the strongest model the analyst uses, given the same warehouse, twelve read-only lookups per question and an instruction to re-check its work, with none of the analyst's design. It scored 92 and 91, 183 of 200. So the design adds 3 and 6 points, eight of those nine questions on the hard kind, and a strong model on a well-built warehouse is already good. What the design adds is a guarantee rather than a cleverer model: code works out the exact records behind each figure and attaches every verified problem that touches them, so a known problem cannot be left out of an answer. The round before, without that rule, scored 267 of 300 (89%) on three other unseen companies. The write-up has every score, the protocol and what changed between rounds: [docs/evidence/blind-companies-2026-11.md](docs/evidence/blind-companies-2026-11.md).

**See it as an engagement.** [`engagement/`](engagement/README.md) wraps this work in a simulated client engagement: discovery, rollout and rollback, security, runbook, handover, a 90-day review and a product feedback memo. `python -m engagement` runs its twelve seeded failures in about 10 seconds, with no database.

It runs on a schedule, watches itself, and has been broken on purpose five ways to prove it fails loudly and recovers. It also builds a question set an AI finance assistant can be judged on and trained with, with every answer computed from the data rather than written by hand or by a model.

## What it does

```
Odoo (CRM, Sales, Invoicing)
   │  clearledger run: lock, extract (JSON-RPC, incremental, retries), dbt build, monitors
   ▼
raw.*        every version of every record, deletes noted
   │  dbt
   ▼
staging → intermediate → marts
                          revenue_by_customer   billed, paid, open per customer
                          receivables_aging     what is owed, by days late
                          deal_to_cash          won deal → order → invoice → payment
                          overdue_invoices      what is late, with what collections must check first
   │
   ├─ clearledger trace  any number → the records behind it, checked to add up
   ├─ clearledger mcp    read-only, cited tools for AI agents: ask the warehouse
   ├─ monitors           fresh? complete? same totals as Odoo? → alerts file and webhook
   ├─ drills             five failures on purpose, each caught and recovered
   ├─ ChangeLens         lineage, owners, rules, incidents: what a change would break
   ├─ eval/              finance questions with SQL answers: train, dev and test sets
   ├─ remit/             the collections agent: plans, drafts, waits for approval, writes to Odoo once
   ├─ voight/            a training ground: fresh copies of this Odoo, finance tasks, a checker that reads the books
   └─ engagement/        the simulated client engagement around all of it, with a one-command demo
```

1. **Extract.** `clearledger extract` reads deals, customers, orders, invoices and payments through Odoo's API, the way you would at a client: no database access to the ERP needed. It fetches only what changed since the last load, so a rerun stores nothing new. A field the load needs going missing stops the load and names the field; a custom field a client adds is picked up automatically.
2. **Keep history.** Raw tables are append-only, one row per saved version of a record. When accounting reopens a posted invoice and changes it, both versions stay. When a record is deleted in Odoo, the load notices and records it.
3. **Model.** dbt turns raw records into three finance tables in US dollars, plus the list of overdue invoices Remit works from. Every row carries the Odoo ids it was built from.
4. **Check.** `dbt build` runs 29 checks (dbt tests). The build's own total is 51 because it also counts the 22 models it builds: 29 checks plus 22 models. Sixteen hard checks fail the build if the finance tables stop matching Odoo or lose a key. Thirteen warn: twelve source-quality checks that list the real-world mess (a customer entered twice, an invoice changed after posting, euro invoices, a deal marked won with no order, an invoice dated after the as-of date, a payment sent twice, a deleted record and others) and one that lists where payments and invoices disagree. Each is handled in the models and listed for a person to fix at the source. See [docs/checks.md](docs/checks.md).
5. **Trace.** `clearledger trace` expands a number into its records and checks they add up. A test runs it on every customer and every won deal.
6. **Guard changes.** ChangeLens, the data change review in [`clearledger/changelens/`](clearledger/changelens/), reads the dbt project for column-level lineage, owners and rules, and runs from this repository with no network or model call. Proposing to drop a column from the aging table returns BLOCK: it names month-end close and the collections queue as the reports that would break, and finance as the team that must sign off ([example](docs/examples/preflight-drop-column.txt)).
7. **Run and watch.** `clearledger run` does one load, build and check under a database lock, so a second run started at the same time skips instead of loading twice. Run it from cron or with `--every`. Five monitors follow each run (a monitor is one check outside dbt, run after the build; `clearledger run` and `clearledger monitor` report one result per monitor, and a report that names four has left one out): did the load succeed, is the data fresh, did any table shrink, did Odoo's fields change, and does the warehouse bill the same total as Odoo itself. Failures go to an alerts file and, if set, a Slack or Teams webhook.
8. **Break it on purpose.** `clearledger.drills` takes Odoo down mid-schedule, starts two runs at once, adds then deletes a custom field in Odoo, deletes invoices from the warehouse, and lets the data go stale. Each is caught and recovered from ([report](drills/report.json)). Two drills found real problems, written up as postmortems in `changelens/incidents/`: a schema change that waited forever on a reader's lock (INC-002), and lost rows that every dbt check missed because the checks compare the warehouse with itself (INC-004). The fix for the second is the monitor that asks Odoo.
9. **Let an agent ask.** `clearledger mcp` serves six tools to any AI agent over MCP (the same tools run as `clearledger tool <name>` on the command line): find a customer, summarize what they owe, list invoices, follow won deals to cash, run one read-only query, and check citations. Every row carries the exact Odoo record version it came from, `query` runs as a database role that can only read the modeled tables, and `check_citations` confirms a cited record is real and current. An agent cannot cite what it was not shown, and a person can check any answer without trusting the agent. [`voice/`](voice/README.md) puts the same six tools behind a voice agent on ElevenAgents, with the tools still running next to the warehouse.
10. **Evaluate and train.** `eval/` builds 184 finance questions over 31 customers, six kinds, from the same records retrieval would hand a model, mess included. Answers come from SQL. Train, dev and test never share a customer, and the build fails if any customer, question, invoice or record set crosses a split. Train is exported as chat examples for fine-tuning. See the [dataset card](eval/DATASET.md) and [results](eval/RESULTS.md).
11. **Collect.** [Remit](remit/README.md) is a collections agent on top of the warehouse. Each morning it plans the playbook's next step for every late customer, holds what a person must look at first (credit not yet matched, an invoice changed after posting, a dispute tag, an instruction hidden in invoice text), drafts the reminder, and waits for approval. Approved actions are written into Odoo once, through three allowed calls, and survive a crash without writing twice. A 90-day simulation on this company found it does not move the late balance, which is mostly over 60 days old, but cuts the wait for a first reminder from 5 days to 1 and saves the person about 18 calls.
12. **Train.** [Voight](voight/README.md) turns this company into a training ground for finance agents (an RL environment). Each episode is a fresh one-second copy of the Odoo database with one payment or credit note to apply. The agent works through six tools; a checker reads the copy's books and scores the result, failing any attempt that changed something outside its task. 215 tasks, split by customer, the test split pinned by its hash.

## The data

The company is simulated, but the system is real. `clearledger.simulate` runs ten months of business through an actual Odoo 17 using Odoo's own logic: 145 deals (74 won, 41 lost, 30 open), orders confirmed from the won deals, 72 invoices raised through Odoo's invoicing wizard, and 59 payments, some late and some partial. Then it does what operations do to data after it has been loaded once: enters a customer twice, reopens and changes a posted invoice, bills three customers in euros, marks a deal won with no order, and deletes a draft invoice. The warehouse is loaded between those steps, so the mess arrives the way it would in production. The simulation is seeded, so it builds the same company every time.

Billed in total: $1,379,155.41. Still owed: $362,891.89, of which $118,375.00 is more than 90 days late.

These figures, and the counts in the results below, are from the October 2026 build. The setup script downloads the current Odoo 17 nightly, and a newer nightly gives a slightly different company from the same seed: a rebuild on 2026-11-29 billed $1,342,642.91, left $326,379.39 owed and produced 178 questions instead of 184, with seven of the thirteen source-quality checks firing. Every check, test, monitor and drill still passed on it, and the platform's own totals matched Odoo's.

## Results

| What | Result |
| --- | --- |
| Loads | 3 runs; the third, with nothing changed in Odoo, stored 0 records |
| Failure drills | 5 of 5 caught and recovered: Odoo down (fails in 6 s, catches up after), two runs at once (one skips), a custom field added and removed (warned, value loaded), 3 invoices lost from the warehouse (caught against Odoo, repaired in under a second), 3 hours stale (fails) |
| Checks | 29 in `dbt build`: 16 hard checks pass, 13 source-quality checks warn, each naming the records behind a planted problem ([list](docs/checks.md)) |
| Traceability | Every customer and every won deal traces to records that add up (`tests/test_warehouse.py`) |
| A real bug the checks caught | Partners with no email were being merged into one customer; recorded as `changelens/incidents/INC-001.md` |
| Analyst on unseen companies | **192 of 200 (96%)** over two fresh companies M and N, each scored once on frozen code (95, 97): 72/72 plain, 78/86 caveat, 42/42 cannot tell. Opus with the same warehouse, a lookup loop and none of the analyst design: 92 and 91. The round before, on J, K and L: 267 of 300 ([evidence](docs/evidence/blind-companies-2026-11.md)) |
| Model on the question set | On the built-in demo company's test split (October 2026), Claude Sonnet: 47 of 47 on test with or without being told how the records are messy; answering 0 to everything gets 23 ([details](eval/RESULTS.md)) |
| Agent with tools | Same demo company: Sonnet given only the questions and the tools: 46 of 47 correct, and all 73 of its citations real and current. The miss cited a real record and still had the wrong number, which is why answers are graded and cited separately ([details](eval/RESULTS.md)) |
| Analyst agent | A question-to-SQL agent that works on this warehouse and a second, ads dataset: 102 of 103 held-out questions right with Sonnet, and all 18 requests that would expose small groups refused by the tool ([analyst/](analyst/README.md)) |
| Rebuilt from nothing | A fresh Odoo, a fresh warehouse, the same seed: all 184 answers came out identical |
| Hand-off test | A fresh agent given only the docs fixed a broken morning (a failed run plus two invoices lost from the warehouse) in seven commands; its six complaints about the runbook were fixed ([write-up](docs/handoff-test.md)) |
| CI | Each run builds Odoo from source, simulates the year, loads it, runs every check, test and drill, and rebuilds the dataset; green on the first run, about 8 minutes |

## Run it

Needs Python 3.11 and Postgres 16 with a role named `odoo` that can create databases and roles (`CREATEDB CREATEROLE`; the CRM server makes a read-only role) (by default on a socket in `/tmp`; set `PGHOST` and friends otherwise, as [CI](.github/workflows/ci.yml) does). On Postgres 16 the setup also grants that role `SET` on the read-only roles it creates (`grant <role> to current_user with set true`), because 16 no longer lets a role that created another switch to it without that grant; older versions need nothing extra.

The `/tmp` socket and the role without a password are what the repo's local script sets up (`scripts/odoo-local.sh`). On a standard Ubuntu Postgres the socket is `/var/run/postgresql`, the `odoo` role does not exist, and local connections use peer authentication. Start the server, create the role with a password, and point everything at TCP on localhost (the same variables [CI](.github/workflows/ci.yml) sets):

```bash
sudo -u postgres psql -c "CREATE ROLE odoo LOGIN CREATEDB CREATEROLE PASSWORD 'choose-a-password'"
export PGHOST=localhost PGUSER=odoo PGPASSWORD=choose-a-password
export CLEARLEDGER_PGHOST=localhost CLEARLEDGER_PGPASSWORD=choose-a-password
export CLEARLEDGER_DSN="host=localhost dbname=warehouse user=odoo"
```

The `odoo-local.sh install` step downloads and builds Odoo 17 and needs about 1.2 GB and about 5 minutes.

```bash
python3.11 -m venv .venv && .venv/bin/pip install -r requirements.txt
scripts/odoo-local.sh install        # Odoo 17 Community from its official source
scripts/odoo-local.sh reset          # demo database "acme" with CRM, Sales, Invoicing
createdb -h /tmp -U odoo warehouse   # on a standard Ubuntu install: createdb warehouse (uses PGHOST and PGUSER from above)
.venv/bin/python -m clearledger.demo         # simulate, load three times, dbt build (about 3 minutes)
.venv/bin/python -m clearledger.cli trace revenue_by_customer northwind
CLEARLEDGER_TESTS_ALLOW_REAL_NAMES=1 .venv/bin/python -m pytest -q   # only on a stack you built for this
.venv/bin/python -m clearledger.cli run      # one scheduled run: load, build, monitors
CLEARLEDGER_DRILL_ODOO_STOP="scripts/odoo-local.sh stop" CLEARLEDGER_DRILL_ODOO_START="scripts/odoo-local.sh start" \
  .venv/bin/python -m clearledger.drills     # the five failure drills (demo stack only)
.venv/bin/python eval/build.py       # the question set and its card
```

`eval/build.py` rewrites seven committed files (timestamps, load run ids and data counts that depend on how many load runs your warehouse holds), so it leaves a dirty working tree. Run it on a scratch branch, or discard the changes afterward with `git checkout -- eval drills`.

Plain `pytest -q` skips the analyst agent's tests: they run only with `ANALYST_TESTS=1`, in their own environment, after the ads demo database exists (the commands CI runs):

```bash
python3.11 -m venv .venv-analyst
.venv-analyst/bin/pip install -r requirements.txt -r analyst/requirements.txt
export ANALYST_ADS_DSN="host=localhost dbname=adsdemo user=odoo"
.venv-analyst/bin/python -m analyst.ads.simulate --admin-dsn "host=localhost dbname=postgres user=odoo"
CLEARLEDGER_TESTS_ALLOW_REAL_NAMES=1 ANALYST_TESTS=1 ANALYST_TESTS_NEED_DB=1 .venv-analyst/bin/python -m pytest -q analyst
```

Without the `simulate` step the database-backed analyst tests fail with `database "adsdemo" does not exist`.

Tests refuse to start when a database, role, Voight prefix, Odoo folder or episode port setting resolves to one of the stack's usual names (`warehouse`, `acme`, `adsdemo`, `vtgolden`, `vte_`, `.odoo`, port 8070 and the two reader roles), because a test run by hand would otherwise fall back to them; the check is in `conftest.py` and `clearledger/real_names.py`. `./scripts/ci-tests.sh` sets every one to its own CI value, and `CLEARLEDGER_TESTS_ALLOW_REAL_NAMES=1` lets the tests run on a stack you built only for this, as in the commands above. pytest's `--noconftest` and `--confcutdir` options skip this check, so do not use them here.

Every pull request runs the shared pipeline in `.pipeline/`: leaked secrets, package holes, code mistakes
and workflow safety, then the tests that need no Odoo
(`scripts/ci-tests.sh` and `scripts/ci-analyst-tests.sh`). `./scripts/ci-local.sh` runs
the same on your machine, and the pre-push hook does it for you once you turn it on with
`git config core.hooksPath .pipeline/hooks`.

`./scripts/end-to-end.sh` runs everything else too, the same as the weekly
[CI](.github/workflows/ci.yml), on its own copy of the stack: Odoo in `build/odoo-ci` on port 8169,
and the databases `acme_ci`, `warehouse_ci`, `adsdemo_ci`, `vtgolden_ci` and `vte_ci_*`, which it
creates and drops. It never touches `acme`, `warehouse` or `adsdemo`: it refuses to start if any setting the checks
read is missing or names one of the real databases, roles or ports, or if any of its own names
already exists. The first run installs Odoo 17
into `build/odoo-ci` (about 1.3 GB, a few minutes), and later runs reuse it. It needs Python 3.11
and a Postgres server; without them it lists each check as skipped. It sets those names through settings the code reads, and each setting defaults to the
usual name, so the commands above are unchanged (`ODOO_DB`, `ODOO_HOME`, `ODOO_HTTP_PORT`, `CLEARLEDGER_DSN`, `CLEARLEDGER_PGDATABASE`,
`ANALYST_ADS_DSN`, `VOIGHT_SOURCE_DB`, `VOIGHT_GOLDEN_DB`, `VOIGHT_DB_PREFIX`, `VOIGHT_ODOO_PORT`,
`CLEARLEDGER_READER_ROLE`, `ANALYST_ADS_READER_ROLE`). GitHub runs all of it once a week, on Monday,
on a clean machine.

Day-to-day operation, failures and hand-off notes are in the [runbook](docs/runbook.md).

## Scope

This shows the data side of an ERP engagement end to end: extraction, trust, traceability, reliability, and an analyst a finance team can question in plain English, with a runbook for the team that takes it over.

What it has and has not been run on: every company here is simulated, but each one lives in a real Odoo 17 and was built through Odoo's own logic, and the platform reaches it only through Odoo's API, the way it would at a client. The demo company is rebuilt from nothing on every CI run. Thirteen more companies (B to N) were built by separate authors to test the platform on books it had not seen. It has not run on a real client's books, and no result here claims that.

Next would be a second source system (a CRM or accounting export next to Odoo) and a first run on real books under a read-only login.

## License

MIT. Odoo Community is LGPL v3 and is downloaded at setup, not included.
