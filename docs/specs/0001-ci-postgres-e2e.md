# SPEC-0001: Run the backend tests on Postgres in CI and add an extraction smoke test

| Item | Value |
| :--- | :--- |
| Status | Ready for implementation |
| Owner | Ahmet Emre Kurt (Package C: `.github/`, `backend/tests/` setup) |
| Branch | The branch that the owner creates from the current `main` (suggested name: `feat/ci-postgres`) |
| Source | `docs/proposals/ci-postgres-e2e/` (prepared by Mehmet Akif Çavuş, merged in #21) |
| Language | ASD-STE100 Simplified Technical English |

## 0. How to use this spec

1. Read all of this spec before you change a file.
2. Do only the work that this spec gives.
3. If a step in this spec is not possible or is wrong, stop. Report the problem. Do not find a different solution.
4. The owner gives you a branch that starts from the current `main`. Work only on that branch. Do not create a different branch. Do not fetch or pull.
5. Each requirement has an identifier (`REQ-nn`). Each acceptance check has an identifier (`AC-nn`). Write these identifiers in the pull request description.
6. Do not change this file.

## 1. Purpose

The CI runs the backend tests only on SQLite. SQLite does not show some errors that occur on Postgres. Examples are the scale of `NUMERIC` values, enum constraints and type errors.

The CI also does not send a real KAP report through the full stack. The docker job uploads only a small fake PDF.

This spec adds two checks to the CI:

1. A new job, `backend-postgres`. It runs all backend tests on a Postgres service.
2. A new step in the `docker` job, "Extraction smoke test". It sends the real IRF report through the running stack and examines the result through the API.

## 2. Background

- In the reviews of #18 and #19, three errors were found at the boundaries between packages. The SQLite tests did not find these errors.
- Mehmet Akif Çavuş prepared a patch for this change. The patch is in `docs/proposals/ci-postgres-e2e/ci-postgres-e2e.patch`. He did not apply it, because `.github/` and the test setup are the area of Package C.
- The patch applies without errors on `main` at commit `954a98c`.
- On that commit, the full suite passed on Postgres 16 with the patch: 340 passed, 1 skipped. The extraction smoke test gave the expected result: 23 rows, status `ok`, basis `total`, BGP weight `0.1059`.

## 3. Scope

### 3.1 In scope

- `backend/tests/conftest.py`
- `.github/workflows/ci.yml`
- `.github/workflows/evaluation.yml` (only the cache setting, REQ-08)
- `README.md` (only the development section, REQ-11)
- Removal of `docs/proposals/ci-postgres-e2e/`

### 3.2 Out of scope

- Application code (`backend/app/`, `backend/storage/`, `backend/extraction/`, `backend/exposure/`).
- The database schema, the models and the migrations.
- Other CI jobs and steps, except the changes that this spec gives.
- The branch protection settings on GitHub. The owner does this step manually (section 10).

## 4. Definitions

| Term | Meaning |
| :--- | :--- |
| Test database | A Postgres database that only the tests use. Its name ends with `_test`. |
| Development database | The database of the local stack, `fund_platform`. It can contain data that you must keep. |
| Smoke test | A short test on the running stack that shows that the main path operates. |

## 5. Requirements

### 5.1 Test fixture (`backend/tests/conftest.py`)

- **REQ-01:** When `TEST_DATABASE_URL` is not set, the `session_factory` fixture must operate as it does now: SQLite in memory, foreign keys on.
- **REQ-02:** When `TEST_DATABASE_URL` is set, the `session_factory` fixture must use that database. For each test, it must delete all tables, create all tables, give the session factory and then dispose of the engine.
- **REQ-03:** The fixture must refuse a `TEST_DATABASE_URL` whose database name does not end with `_test`. It must stop the test run with a clear message before it deletes a table.
  - Reason: REQ-02 deletes all tables. A wrong URL can delete the development database.
  - This requirement is not in the patch. Add it.
  - Use `sqlalchemy.engine.make_url(url).database` to get the name.
- **REQ-04:** The module docstring must tell how the fixture selects the database.

### 5.2 New CI job (`.github/workflows/ci.yml`)

- **REQ-05:** The workflow must have a job with the name `backend-postgres`. The job must agree with the patch:
  - `runs-on: ubuntu-latest`, `timeout-minutes: 10`, working directory `backend`.
  - A service `postgres` with the image `postgres:18.6-alpine`, user `fund`, password `fund`, database `fund_test`, port `5432:5432` and a `pg_isready` health check.
  - The environment `TEST_DATABASE_URL=postgresql+psycopg://fund:fund@127.0.0.1:5432/fund_test`, `LLM_API_KEY=""` and `LLM_MODEL=""`.
  - The steps: checkout, `setup-uv`, `uv sync --locked`, `uv run pytest`.
- **REQ-06:** The Postgres image tag in the job must be the same as the tag of the `postgres` service in `docker-compose.yml`. Today the tag is `18.6-alpine`. If `docker-compose.yml` has a different tag when you start, use the tag from `docker-compose.yml`.
- **REQ-07:** The comment at the top of `ci.yml` must list `backend-postgres` in the required status checks.

### 5.3 Extraction smoke test (`.github/workflows/ci.yml`, job `docker`)

- **REQ-08:** Each `setup-uv` step whose `working-directory` is `backend` must set `cache-dependency-glob: uv.lock`. This applies to the `backend` job, to the new steps, and to `evaluation.yml`.
  - Reason: `setup-uv` reads the glob relative to its working directory. The value `backend/uv.lock` finds no file, so the cache never becomes invalid.
- **REQ-09:** The `docker` job must have a step with the name `Extraction smoke test`. The step must come after "Upload smoke test" and before "Migration round trip". A `setup-uv` step must come before it.
- **REQ-10:** The smoke test step must run `uv run python -m scripts.ingest_corpus IRF` two times on the running stack, and it must fail if one of these conditions is not true:
  1. The output of the first run has a line that agrees with `^IRF +saved +document [0-9]+, 23 rows, ok$`.
  2. `GET /documents/{id}/holdings` gives 23 holdings.
  3. `run.status` is `ok`.
  4. All holdings have `weight_basis = total`.
  5. The BGP holding has the weight `0.1059`.
  6. The output of the second run has a line that starts with `IRF` and then `skipped`.

### 5.4 Documentation and cleanup

- **REQ-11:** `README.md`, section "Ayrı ayrı geliştirme", must tell how to run the backend tests on Postgres locally. Write the text in Turkish, as the rest of the README. It must include:
  - the command that creates a test database in the compose Postgres;
  - the command that runs `pytest` with `TEST_DATABASE_URL`;
  - a warning: the database name must end with `_test`, because the tests delete all tables.
- **REQ-12:** The commit must remove the folder `docs/proposals/ci-postgres-e2e/`.
- **REQ-13:** The change must not touch a file outside section 3.1.

## 6. Acceptance criteria

| ID | Condition | Action | Expected result | Requirement |
| :--- | :--- | :--- | :--- | :--- |
| AC-01 | `TEST_DATABASE_URL` is not set | Run `uv run pytest` in `backend/` | All tests pass. The count is the same as on `main`. | REQ-01 |
| AC-02 | `TEST_DATABASE_URL` points to a database `fund_test` | Run `uv run pytest` in `backend/` | All tests pass. The count is the same as in AC-01. | REQ-02 |
| AC-03 | `TEST_DATABASE_URL` points to `fund_platform` | Run `uv run pytest tests/test_documents.py` | The run stops with a message about the `_test` name. No table in `fund_platform` changes. | REQ-03 |
| AC-04 | The pull request is open | Look at the CI checks | `backend`, `backend-postgres`, `frontend`, `docker` and `hygiene` are green. | REQ-05, REQ-06 |
| AC-05 | The pull request is open | Open the log of the `docker` job | The step "Extraction smoke test" ran and passed. | REQ-09, REQ-10 |
| AC-06 | The pull request is open | Open the log of a `setup-uv` step in `backend` | There is no warning "No file matched". | REQ-08 |
| AC-07 | The branch is ready | Run `git diff --stat main...` | Only the files in section 3.1 changed, and `docs/proposals/ci-postgres-e2e/` is removed. | REQ-12, REQ-13 |

## 7. Implementation procedure

1. Apply the patch from the repository root:

   ```bash
   git apply --check docs/proposals/ci-postgres-e2e/ci-postgres-e2e.patch
   git apply docs/proposals/ci-postgres-e2e/ci-postgres-e2e.patch
   ```

   If `git apply --check` shows an error, stop. `main` changed after this spec. Report the error.

2. Add the guard of REQ-03 to `session_factory` in `backend/tests/conftest.py`. Put it before `drop_all`. Use `pytest.fail(...)` or raise `pytest.UsageError(...)` with a message that names the database.
3. Make sure that the module docstring agrees with REQ-04.
4. Do a check of REQ-06. Compare the image tag in the new job with `docker-compose.yml`.
5. Add the text of REQ-11 to `README.md`.
6. Remove the proposal folder:

   ```bash
   git rm -r docs/proposals/ci-postgres-e2e
   ```

7. Do the verification procedure (section 8).
8. Make one commit. Use this message title: `test: run the backend suite on Postgres in CI and add an extraction smoke test`.
9. Push the branch and open the pull request (section 9).

## 8. Verification procedure

Run all commands from the repository root, except when the step says `backend/`.

### 8.1 Lint and SQLite tests (AC-01)

```bash
cd backend
uv run ruff check .
uv run ruff format --check .
uv run pytest
cd ..
uvx pre-commit run --all-files
```

Write down the test count. All tests must pass.

### 8.2 Tests on Postgres (AC-02)

```bash
docker compose up -d postgres
docker compose exec -T postgres sh -c 'createdb -U "$POSTGRES_USER" fund_test'
cd backend
TEST_DATABASE_URL="postgresql+psycopg://fund:<POSTGRES_PASSWORD from .env>@127.0.0.1:5432/fund_test" uv run pytest
cd ..
```

The count must be the same as in 8.1.

### 8.3 Guard (AC-03)

```bash
cd backend
TEST_DATABASE_URL="postgresql+psycopg://fund:<POSTGRES_PASSWORD from .env>@127.0.0.1:5432/fund_platform" uv run pytest tests/test_documents.py
cd ..
```

The run must stop with the `_test` message. Make sure that the tables in `fund_platform` did not change.

### 8.4 Smoke test on a local stack (REQ-10)

CAUTION: The smoke test writes the IRF report into the database of the stack. If the IRF report is already in that database, the first run prints `skipped` and the check fails. Use a separate compose project, so that your usual data does not change.

1. Stop your usual stack: `docker compose stop`.
2. Start a separate stack:

   ```bash
   docker compose -p fund-ci up -d --build --wait
   ```

3. From `backend/`, run the commands of the step "Extraction smoke test" from `ci.yml`, one by one. Each check must pass.
4. Remove the separate stack and its volumes:

   ```bash
   docker compose -p fund-ci down -v
   ```

   CAUTION: Use `-p fund-ci` in this command. Without it, the command deletes the volumes of your usual stack.

### 8.5 CI (AC-04 to AC-07)

1. Push the branch.
2. Open the pull request.
3. Make sure that all five checks are green.
4. Open the logs and do a check of AC-05 and AC-06.
5. Run `git diff --stat main...` and do a check of AC-07.

## 9. Pull request

- **Title:** the same as the commit title (step 8 of section 7).
- **Description:** use the sections of `.github/pull_request_template.md`. Include:
  - a list of the requirements (`REQ-01` to `REQ-13`) and the result of each acceptance check (`AC-01` to `AC-07`);
  - the test counts from 8.1 and 8.2;
  - a sentence that Mehmet Akif Çavuş prepared the patch (#21), and that REQ-03 is a new addition;
  - a "Rollback" note: there is no database change; to roll back, revert the commit.
- **Reviewers:** Mehmet Akif Çavuş and Yusuf Eren Nalbant.

## 10. Manual steps after the merge (owner only)

The status check `backend-postgres` is not required until the owner adds it. GitHub shows a check in the list only after it ran one time.

1. On GitHub, open **Settings → Branches** (or **Rules → Rulesets**) for `main`.
2. Open the rule for `main`.
3. In "Require status checks to pass", add `backend-postgres`.
4. Save the rule.

## 11. Constraints

- Do not push to `main`. Work only on the branch that you got.
- Do not call a real LLM or a market-data API in a test.
- Do not add a PDF outside `data/raw/`.
- Keep the pull request to the files in section 3.1.
