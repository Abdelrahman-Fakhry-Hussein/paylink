# PayLink — Phase 1 (requirements, design, DevOps foundation)

Bill-payment and wallet backend.

**Team:** Abdelrahman Fakhry Hussein Mohammed (ID 11422025423119), Mohamed Nasr Zaki Mourad (ID 11422025437075).

Stack: **Python 3.12, FastAPI, PostgreSQL, Docker Compose, GitHub Actions, pytest, ruff**.

## Run it (two commands)

```bash
git clone <repo-url> && cd <repo>
docker compose up --build
```

Open http://localhost:8000/health → `{"status":"ok","database":"ok"}`. API docs: http://localhost:8000/docs.

Run the tests without Docker:

```bash
pip install -r requirements-dev.txt
ruff check . && pytest -v
```

## What is in this phase

| Deliverable | Where |
|---|---|
| Requirements pack (summary, stakeholders, 34 user stories with Given/When/Then, 8 NFRs, priorities, ambiguities and decisions) | `docs/requirements.md` (+ `docs/PayLink_Phase1_Report.pdf`) |
| Use-case diagram | `docs/design/use_case.puml` |
| Domain class diagram | `docs/design/domain_class.puml` |
| Sequence: pay a bill | `docs/design/sequence_pay_bill.puml` |
| Sequence: refund a failed payment | `docs/design/sequence_refund_failed.puml` |
| State diagram of the payment | `docs/design/state_payment.puml` |
| ER diagram of the database | `docs/design/erd.puml` |
| Empty app + database in Docker | `Dockerfile`, `docker-compose.yml`, `app/main.py` |
| CI: lint + test + build on every push | `.github/workflows/ci.yml` |
| Prompt log (6 entries, 3 wrong first answers) | `docs/prompt-log.md` |

The `.png` next to each `.puml` is rendered from the source with PlantUML 1.2024.8:

```bash
docker run --rm -v "$PWD/docs/design":/data -w /data plantuml/plantuml:1.2024.8 -tpng *.puml
```

## GitHub settings to do by hand (cannot be stored in files)

1. Repository is **private**; add the instructor and TAs.
2. Settings → Branches → Add rule for `main`: *Require a pull request before merging* (1 approval), *Require status checks to pass* → select `lint-and-test` and `build`, *Do not allow bypassing*.
3. Work on branches, open a pull request, a teammate reviews, merge.
4. Submit: `git tag phase-1 && git push origin phase-1`, then check the pipeline on the tag is green.

## Known simplification

Customer endpoints will not have a login in this course project (the brief grades the backend). Staff endpoints will use an API key. Written in the requirements, decision 10.
