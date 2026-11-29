# SPEC-0004: Frontend: documents, review and correction screen, exposure graph (mock or real data)

| Item | Value |
| :--- | :--- |
| Status | Ready for implementation |
| Owner | Ahmet Emre Kurt (Package C: platform and screens) |
| Branch | The branch that the owner creates from the current `main` (suggested name: `feat/frontend-screens`) |
| Depends on | Nothing. The screens use mock data where the backend is not ready. |
| Mock data | `docs/specs/0004-assets/` (made from real API responses on `main` at `954a98c`) |
| Language | ASD-STE100 Simplified Technical English. All text on the screens is Turkish. |

## 0. How to use this spec

1. Read all of this spec before you change a file.
2. Do only the work that this spec gives.
3. If a step in this spec is not possible or is wrong, stop. Report the problem. Do not find a different solution.
4. The owner gives you a branch that starts from the current `main`. Work only on that branch. Do not create a different branch. Do not fetch or pull.
5. Write the identifiers (`REQ-nn`, `AC-nn`) in the pull request description.
6. Do not change this file or the files in `docs/specs/0004-assets/`.

## 1. Purpose

The demo needs two screens: a review and correction screen, and a graph view. The frontend now has only the default Next.js page.

This spec adds three screens and a data layer:

1. **Documents** (`/`): the uploaded reports and the status of their extraction.
2. **Review and correction** (`/documents/[id]`): the rows of one extraction run, the problems, the PDF page of a row and a correction form.
3. **Fund exposure** (`/funds/[code]`): the look-through result of a fund as a table and as a graph.

Some backend endpoints do not exist yet. One environment variable selects mock data or real data. The screens must operate with both.

## 2. Background (facts on `main` at commit `954a98c`)

### 2.1 Frontend

- Next.js `16.4.3`, React `19.3.0`, Tailwind CSS 4, TypeScript. No other library.
- `next.config.ts` sets `output: "standalone"`, `cacheComponents: true` and `partialPrefetching: true`.
- `frontend/AGENTS.md`: this Next.js version has breaking changes. Read the guides in `frontend/node_modules/next/dist/docs/` before you write code.
- The CI job `frontend` runs `npm ci`, `npm run lint`, `npm run typecheck` and `npm run build`. The build has no backend.
- The CI job `docker` starts the full stack and does `curl -fsS http://localhost:3000`.
- `docker-compose.yml` gives the `web` service `API_URL: http://api:8000`.
- `frontend/.gitignore` ignores `.env*`.

### 2.2 Backend

- There is no CORS configuration. The browser must not call the backend directly. All calls to the backend go from the Next.js server.
- These endpoints exist. The data contract is `docs/veri-sozlesmesi.md`.

  | Endpoint | Gives |
  | :--- | :--- |
  | `GET /documents?limit&offset` | `{items: DocumentOut[], total, limit, offset}`, newest first |
  | `GET /documents/{id}` | `DocumentOut` |
  | `POST /documents` (multipart `file`) | `201` new, `200` already uploaded |
  | `GET /documents/{id}/runs` | `RunOut[]`, newest first |
  | `GET /documents/{id}/holdings?run_id&only_ok&status` | `{run: RunOut, summary: ReportSummary \| null, holdings: Holding[]}` |

- In these responses, decimal values are strings (for example `"40073740.62"`, `"0.1059"`). `value` is always TL (decision 0010). Stored weights are fractions on the total basis (decision 0009): `0.1059` is %10,59.
- A row has no database id in the API. A row is identified by `(extraction_run_id, row_no)`.
- These endpoints do **not** exist yet. Their contracts in section 5.3 are provisional:
  - the PDF of a document;
  - corrections;
  - the exposure of a fund (format: SPEC-0003).

### 2.3 Mock data (`docs/specs/0004-assets/`)

| File | Content |
| :--- | :--- |
| `documents.json` | `GET /documents`: two documents. `1` = `IRF_2026-09.pdf`, `2` = `TPC_2026-09.pdf`. |
| `runs-1.json`, `holdings-1.json` | IRF: run `ok`, 23 rows, no issues. |
| `runs-2.json`, `holdings-2.json` | TPC: run `needs_review`, 21 rows, one issue `weight_value_mismatch` on row 6. |
| `exposure-IRF.json` | SPEC-0003 format, real IRF data. `status = "ready"`, 20 unresolved sub-funds, `coverage` ≈ 0,068, 23 graph nodes. |
| `exposure-FA.json` | SPEC-0003 format, the slide 8 fixture on the total basis. Three fund levels, one unresolved fund `FD`. |

The exposure files were made with a prototype of the SPEC-0003 conversion. When SPEC-0003 is merged, they can be made again with `to_exposure_response()`.

## 3. Scope

### 3.1 In scope

- All files under `frontend/` except `frontend/node_modules/` and build output.
- `docker-compose.yml`: only the `environment` of the `web` service (REQ-04).
- `.env.example` (repository root): only the new frontend variables (REQ-04).
- `README.md`: only a short frontend section (REQ-39).

### 3.2 Out of scope

- All backend code. Do not add an endpoint. Do not add CORS.
- A test framework for the frontend. The checks are lint, typecheck, build and the manual checks in section 8.
- Login and users.
- Styles beyond Tailwind. Do not add a component library.

## 4. Definitions

| Term | Meaning |
| :--- | :--- |
| Data source | `mock` (data from JSON files in the frontend) or `api` (data from the backend). |
| Feature | A group of data calls that can use mock data separately: `documents`, `holdings`, `pdf`, `corrections`, `exposure`. |
| Row key | `(extraction_run_id, row_no)`. It identifies one holding row. |
| Provisional contract | An API contract that this spec uses before the backend has the endpoint. A backend spec can change it. |

## 5. Requirements

### 5.1 Configuration

- **REQ-01:** The frontend must read these environment variables on the server only. Do not use the `NEXT_PUBLIC_` prefix.

  | Variable | Values | Default | Meaning |
  | :--- | :--- | :--- | :--- |
  | `DATA_SOURCE` | `mock`, `api` | `mock` | `mock`: all features use mock data. `api`: all features use the backend, except the features in `MOCK_FEATURES`. |
  | `MOCK_FEATURES` | comma list of `documents`, `holdings`, `pdf`, `corrections`, `exposure` | empty | Used only when `DATA_SOURCE=api`. |
  | `API_URL` | URL | `http://localhost:8000` | Backend base URL. Used only for features that use the backend. |
  | `MOCK_PDF_DIR` | path | `../data/raw` | Folder of the KAP PDFs for the mock PDF feature. |

- **REQ-02:** Read the variables at request time, not at build time. One build must operate with each value of the variables.
- **REQ-03:** An unknown value in `DATA_SOURCE` or in `MOCK_FEATURES` must stop the request with a clear error. The error must name the variable and the value.
- **REQ-04:** Add the variables to these files:
  - `frontend/.env.example` (new): `DATA_SOURCE=mock`, empty `MOCK_FEATURES`, `API_URL=http://localhost:8000`, `MOCK_PDF_DIR=../data/raw`, with one comment line for each.
  - `frontend/.gitignore`: add `!.env.example`, so that the file is not ignored.
  - `.env.example` (root): `DATA_SOURCE=api` and `MOCK_FEATURES=pdf,corrections,exposure`, with a comment: "remove a feature from the list when its endpoint exists".
  - `docker-compose.yml`, service `web`, `environment`: `DATA_SOURCE: ${DATA_SOURCE:-api}` and `MOCK_FEATURES: ${MOCK_FEATURES:-pdf,corrections,exposure}`.
- **REQ-05:** When at least one feature uses mock data, each page must show a badge in the header: `MOCK: <feature list>`. When no feature uses mock data, the badge must not show.

### 5.2 Data layer

- **REQ-06:** Put all data access in `frontend/src/lib/data/`:
  - `config.ts`: reads the variables (REQ-01 to REQ-03) and tells, for each feature, if it uses mock data.
  - `api.ts`: the backend implementation.
  - `mock.ts`: the mock implementation.
  - `index.ts`: the functions that pages use. Each function selects `api.ts` or `mock.ts` from the feature of the function.
- **REQ-07:** `index.ts` must give these functions. Use these names.

  | Function | Feature | Backend call |
  | :--- | :--- | :--- |
  | `listDocuments(limit, offset)` | `documents` | `GET /documents` |
  | `getDocument(id)` | `documents` | `GET /documents/{id}` |
  | `listRuns(documentId)` | `documents` | `GET /documents/{id}/runs` |
  | `uploadDocument(file)` | `documents` | `POST /documents` |
  | `getHoldings(documentId, {runId, onlyOk, status})` | `holdings` | `GET /documents/{id}/holdings` |
  | `getPdf(documentId)` | `pdf` | provisional, REQ-10 |
  | `listCorrections(documentId, runId)` | `corrections` | provisional, REQ-11 |
  | `saveCorrection(documentId, runId, rowNo, input)` | `corrections` | provisional, REQ-11 |
  | `getExposure(fundCode, {includeGraph})` | `exposure` | provisional, REQ-12 |

- **REQ-08:** The mock and the backend implementation must give the same TypeScript types. A page must not know which implementation it uses.
- **REQ-09:** A backend `404` must become a "not found" result that a page can show. A network error, a `5xx` or a missing endpoint must show a Turkish error message on the page. It must not stop the full page.

### 5.3 Provisional contracts (backend not ready)

- **REQ-10 (PDF):** `GET /documents/{id}/pdf` gives the PDF with `Content-Type: application/pdf`.
  - The browser gets the PDF through a Next.js route handler: `/api/documents/[id]/pdf`. In `api` mode, it streams the backend response. In mock mode, it reads `<MOCK_PDF_DIR>/<CODE>/<original_filename>`, where `<CODE>` is the text before the first `_` of `original_filename`.
  - If the file is not found, the route handler gives `404`. The screen then shows a Turkish message: the PDF is not available, with the reason.
- **REQ-11 (corrections):**
  - `GET /documents/{id}/runs/{run_id}/corrections` gives `Correction[]`.
  - `POST /documents/{id}/runs/{run_id}/holdings/{row_no}/corrections` with the body `{field, value, note}` gives `201` and one `Correction`.
  - `Correction` = `{id: number, row_no: number, field: string, old_value: string | null, new_value: string, note: string, created_at: string}`.
  - `field` is one of `value`, `weight`, `isin`, `held_fund_code`, `asset_type`.
  - Decimal values are strings. `weight` is a fraction (`"0.1059"`).
  - Mock: keep the corrections in memory on the server. They can disappear when the server restarts. Each `id` must be unique while the server runs.
- **REQ-12 (exposure):** `GET /funds/{fund_code}/exposure?include_graph=true|false` gives the `ExposureResponse` of SPEC-0003, section 5.2.
  - Mock: give `exposure-<CODE>.json` if it exists. Else give "not found".
  - If `includeGraph` is false, remove `graph` from the mock result (set it to `null`).

### 5.4 Types

- **REQ-13:** Make the types of the existing endpoints from the OpenAPI document of the backend. Do not write them by hand.
  - Add `openapi-typescript` with the exact version `7.4.4` as a dev dependency.
  - Write the OpenAPI document to `frontend/src/lib/api/openapi.json`. Run this from `backend/`:

    ```bash
    uv run python -c "import json; from app.main import app; print(json.dumps(app.openapi(), indent=2))" > ../frontend/src/lib/api/openapi.json
    ```

  - Add the script `"gen:api": "openapi-typescript src/lib/api/openapi.json -o src/lib/api/schema.d.ts"` to `package.json`.
  - Commit `openapi.json` and `schema.d.ts`. The build must not need the backend.
- **REQ-14:** Write the types of the provisional contracts (REQ-10 to REQ-12) by hand in `frontend/src/lib/api/provisional.ts`. Put this comment at the top: "Provisional: replace with generated types when the endpoint exists (SPEC-0004, REQ-14)."

### 5.5 Mock data

- **REQ-15:** Copy the files of `docs/specs/0004-assets/` to `frontend/src/lib/mock/data/` without a change. `mock.ts` imports them. Do not read `docs/` at run time.
- **REQ-16:** The mock must give the same results as the backend for the same request:
  - `listDocuments`: paging with `limit` and `offset`, newest first;
  - `getHoldings` with `runId`: the run must belong to the document, else "not found";
  - `getHoldings` with `status`: only rows with that status; `run.holding_count` stays the count of all rows;
  - `getHoldings` with `onlyOk`: the latest run whose status is `ok`, else "not found";
  - `uploadDocument` in mock mode: do not change the mock data; give a clear Turkish message that upload needs `DATA_SOURCE=api`.

### 5.6 Common UI

- **REQ-17:** All text on the screens must be Turkish. Field names of the API can show as they are (for example `needs_review`) when they are labels of a status.
- **REQ-18:** Formats:
  - TL amounts: `Intl.NumberFormat("tr-TR", {minimumFractionDigits: 2, maximumFractionDigits: 2})` and the text ` TL`. Example: `"40073740.62"` → `40.073.740,62 TL`.
  - Weights (fractions, string or number): `Intl.NumberFormat("tr-TR", {style: "percent", minimumFractionDigits: 2, maximumFractionDigits: 2})`. Example: `"0.1059"` → `%10,59`.
  - Dates: `tr-TR`, `dd.mm.yyyy`.
  - Do not do arithmetic on the decimal strings, except for REQ-21 (summary gap).
- **REQ-19:** A layout with a header on all pages: the product name, links to `Dokümanlar` (`/`) and `Fon maruziyeti` (`/funds`), and the badge of REQ-05.
- **REQ-20:** Status badges with the same colors on all screens: `ok` and `ready` green; `needs_review` and `not_ready` amber; `unresolved` orange; `cut_off` gray.

### 5.7 Screen 1: Documents (`/`)

- **REQ-21:** A table of the documents from `listDocuments(50, offset)`:
  - Columns: `#` (id), file name, upload date, status of the latest run, model, row count, issue count.
  - The status, model, row count and issue count come from the first item of `listRuns(id)`. If a document has no run, show `Çıkarım yok`.
  - Each row links to `/documents/[id]`.
  - Paging buttons when `total` is more than 50. Keep `offset` in the URL (`?offset=50`).
- **REQ-22:** An upload form for one PDF. It calls `uploadDocument` on the server (a Server Action or a route handler). After the upload, show `Yeni doküman` (201) or `Bu PDF zaten yüklü` (200), and a link to the document.
- **REQ-23:** The page must render when the list is empty: show `Henüz doküman yok`.

### 5.8 Screen 2: Review and correction (`/documents/[id]`)

- **REQ-24:** Header area:
  - File name, fund code, period (`period_start` – `period_end`) and report kind. The fund code and the period come from `summary`, or from the first holding if `summary` is `null`.
  - A run selector with all runs of `listRuns(id)`: status, model, date. The selected run is in the URL (`?run=<uuid>`). Without `?run`, show the latest run.
  - A link `Fon maruziyeti` to `/funds/<fund code>`.
- **REQ-25:** Summary card from `summary`:
  - The six amounts: portfolio value, cash equivalents, receivables, other assets, liabilities, total value.
  - The gap: the sum of the first five minus the total value. If the absolute gap is more than 1,00 TL, show it with the amber color.
  - If `summary` is `null`, show `Özet tablo bulunamadı`.
- **REQ-26:** Issues:
  - Show the report-level issues (`row_no = null`) in a box above the table, with `code` and `message`.
  - Show the number of issues of each row in the table.
- **REQ-27:** Holdings table:
  - Columns: row no, name, asset type, ISIN, fund code, value (TL), weight (%), basis, status, issues.
  - Rows with `needs_review` have an amber background.
  - A filter `Tümü` / `İnceleme bekleyen`. It uses the `status` parameter and the URL (`?status=needs_review`).
  - A row that has a correction shows the new value, the old value struck through, and the badge `düzeltildi`.
- **REQ-28:** Row panel. A click on a row opens a panel at the side (`?row=<row_no>` in the URL):
  - All fields of the row, the issues of the row, and the `quote` in a monospace box.
  - The PDF: an `iframe` with the source `/api/documents/<id>/pdf#page=<page>`. If the PDF is not available, show the message of REQ-10 and the `quote`.
  - The correction form:
    - Field selector with the five fields of REQ-11.
    - New value. For `weight`, the user writes a percent in Turkish format (`10,59`). Convert it to a fraction string (`"0.1059"`) before the call.
    - For `value`, the user writes TL in Turkish format (`40.073.740,62`). Convert it to `"40073740.62"`.
    - For `asset_type`, use a selector with the nine values of the data contract.
    - Note: required, at least 3 characters.
    - Show a Turkish error under a field if the input cannot be converted.
    - After a successful save, show the correction in the table and in the panel without a full page reload.
    - When `corrections` uses mock data, show under the form: `Düzeltmeler şu an mock: sunucu yeniden başlayınca silinir.`

### 5.9 Screen 3: Fund exposure (`/funds` and `/funds/[code]`)

- **REQ-29:** `/funds`: a form with one field, the fund code. It opens `/funds/<CODE>` (upper case). Under the form, show links to `IRF` and `FA` with the text `Örnek`.
- **REQ-30:** `/funds/[code]` uses `getExposure(code, {includeGraph: true})`. If the result is "not found", show `Bu fon için maruziyet verisi yok` and the fund code.
- **REQ-31:** Header area:
  - The root fund, the reference date and the weight basis.
  - The status badge. If `status = "not_ready"`, show all `warnings` and the count of `review_rows` under it.
  - The coverage as a percent with a bar. Tell in one sentence what coverage means: `Açılabilen ağırlığın oranı`.
  - The total.
- **REQ-32:** Exposures table, in the order of the API:
  - Columns: name (`label`), type (`kind` badge and `asset_type`), ISIN, currency, weight (%), and a horizontal bar for the weight (CSS only).
  - A click on a row shows its `paths` under the row. Show each path as labels joined with ` → `. Get the labels from `graph.nodes` by key. If a key is not in `graph.nodes`, show the key.
- **REQ-33:** Unresolved funds: a table with fund code, weight (%) and reason. Show `no_report` as `Rapor yok` and `below_cutoff` as `Eşik altında`.
- **REQ-34:** Inputs: a small table of `inputs` (fund code, period end, run). If `document_id` is set, link the fund code to `/documents/<document_id>`.
- **REQ-35:** Graph view, in a tab or a section next to the table:
  - Use `vis-network` with the exact version `9.1.9`, in a client component. Load it only on the client (no server rendering of the graph).
  - Before you write it, read the package files in `node_modules/vis-network/` and use the standalone build with its types.
  - Nodes from `graph.nodes`, edges from `graph.edges`, with arrows from fund to holding.
  - Hierarchical layout, from the root fund to the leaves.
  - Node colors: fund blue, leaf gray, unresolved fund orange with a dashed border, cut-off fund gray with a dashed border (use `kind` of the matching exposure).
  - Edge labels: the edge weight as a percent (REQ-18).
  - A click on a node selects the same row in the exposures table and shows its paths.
  - The graph must stay usable with 100 nodes: no freeze, zoom and drag must operate.
  - If `graph` is `null`, show `Graf verisi yok`.

### 5.10 Build, rendering and documentation

- **REQ-36:** `npm run build` must pass with each value of `DATA_SOURCE`, with no backend. No page can call the backend at build time. Read the Next.js 16 guides about `cacheComponents` and dynamic data, and use what they tell for request-time data.
- **REQ-37:** With the full stack (`docker compose up`) and the default compose values, `curl -fsS http://localhost:3000` must give `200`, also when the database is empty.
- **REQ-38:** The browser must not call `API_URL`. Do a check in the network panel of the browser (AC-12).
- **REQ-39:** `README.md`: add a short Turkish section "Frontend: mock ve gerçek veri". It tells the variables of REQ-01, two examples (all mock; real data with mock `pdf,corrections,exposure`) and how to make `schema.d.ts` again (REQ-13).
- **REQ-40:** The change must not touch a file outside section 3.1.

## 6. Acceptance criteria

| ID | Condition | Action | Expected result | Requirement |
| :--- | :--- | :--- | :--- | :--- |
| AC-01 | `DATA_SOURCE` not set | `npm run dev`, open `/` | Two documents (TPC, IRF). Badge `MOCK: documents, holdings, pdf, corrections, exposure`. | REQ-01, REQ-05, REQ-21 |
| AC-02 | As AC-01 | Open `/documents/2` | Run `needs_review`; row 6 amber with 1 issue; filter `İnceleme bekleyen` shows only row 6 | REQ-24, REQ-26, REQ-27 |
| AC-03 | As AC-01 | Open `/documents/1` | Run `ok`, 23 rows; BGP weight `%10,59`; summary total `378.395.976,36 TL` | REQ-18, REQ-25, REQ-27 |
| AC-04 | As AC-01, repo checkout with `data/raw/` | Click a row on `/documents/1` | Panel opens; the PDF shows the page of the row; the `quote` shows | REQ-10, REQ-28 |
| AC-05 | As AC-04 | Correct the BGP weight to `10,60` with a note | The table shows `%10,60`, the old value struck through and `düzeltildi`; the mock warning shows | REQ-11, REQ-27, REQ-28 |
| AC-06 | As AC-04 | Write `abc` as a weight | A Turkish error under the field; no call | REQ-28 |
| AC-07 | As AC-01 | Open `/funds/FA` | Exposures in this order: ASELSAN %50,00, TUPRAS %20,40, TR Devlet Tahvili %16,80, TL Mevduat %10,00, Fund D %2,80; `Fund D` is `unresolved`; graph shows FA → FB → FC → FD | REQ-31, REQ-32, REQ-33, REQ-35 |
| AC-08 | As AC-07 | Click ASELSAN | Two paths: `FA → ASELSAN` %30,00 and `FA → Fund B → ASELSAN` %20,00 (labels from `graph.nodes`; the root has the label `FA`) | REQ-32 |
| AC-09 | As AC-01 | Open `/funds/IRF` | `ready`; 20 unresolved funds with `Rapor yok`; coverage about %6,81; the `IRF` input links to `/documents/1` | REQ-31, REQ-33, REQ-34 |
| AC-10 | As AC-01 | Open `/funds/XYZ` | `Bu fon için maruziyet verisi yok` | REQ-30 |
| AC-11 | `DATA_SOURCE=wrong` | Open `/` | An error that names `DATA_SOURCE` and `wrong` | REQ-03 |
| AC-12 | Full stack up, `DATA_SOURCE=api`, `MOCK_FEATURES=pdf,corrections,exposure`, corpus loaded with `uv run python -m scripts.ingest_corpus` | Open `/`, a document, a fund | Real documents and rows from the backend; badge `MOCK: pdf, corrections, exposure`; no request from the browser to port 8000 | REQ-04, REQ-05, REQ-38 |
| AC-13 | As AC-12, with the backend stopped | Open `/` | A Turkish error message on the page; the header still shows | REQ-09 |
| AC-14 | No backend | `npm run lint`, `npm run typecheck`, `npm run build` with `DATA_SOURCE=mock`, then with `DATA_SOURCE=api` | All pass | REQ-36 |
| AC-15 | Full stack, empty database | `curl -fsS http://localhost:3000` | `200`; the page shows `Henüz doküman yok` | REQ-23, REQ-37 |
| AC-16 | The branch is ready | `git diff --stat main...` | Only the files in section 3.1 | REQ-40 |

## 7. Implementation procedure

1. Read `frontend/AGENTS.md` and the guides in `frontend/node_modules/next/dist/docs/` about the App Router, Server Components, Server Actions, route handlers and `cacheComponents`. Run `npm ci` in `frontend/` first if `node_modules/` does not exist.
2. Read `docs/veri-sozlesmesi.md` and section 5.2 of `docs/specs/0003-exposure-json.md`.
3. Add the configuration (REQ-01 to REQ-05).
4. Make the types (REQ-13, REQ-14).
5. Copy the mock data (REQ-15) and write the data layer (REQ-06 to REQ-12, REQ-16).
6. Write the layout and the common UI parts (REQ-17 to REQ-20).
7. Write Screen 1 (REQ-21 to REQ-23). Do AC-01.
8. Write Screen 2 without the correction form (REQ-24 to REQ-27, and REQ-28 without the form). Do AC-02 to AC-04.
9. Write the correction form (REQ-28). Do AC-05 and AC-06.
10. Write Screen 3 without the graph (REQ-29 to REQ-34). Do AC-07 to AC-10, except the graph parts.
11. Add `vis-network` and write the graph view (REQ-35). Do the graph parts of AC-07 and AC-08.
12. Write the README section (REQ-39).
13. Do the verification procedure (section 8).
14. Make commits with the prefixes `feat:` and `test:` as the repository rules tell. Push the branch and open the pull request (section 9).

## 8. Verification procedure

### 8.1 Static checks and build (AC-14)

```bash
cd frontend
npm ci
npm run lint
npm run typecheck
DATA_SOURCE=mock npm run build
DATA_SOURCE=api npm run build
cd ..
uvx pre-commit run --all-files
```

All commands must pass. Do not start the backend for this step.

### 8.2 Mock mode (AC-01 to AC-11)

```bash
cd frontend
cp .env.example .env.local
npm run dev
```

Do AC-01 to AC-10 in the browser. Then stop the server, set `DATA_SOURCE=wrong` in `.env.local`, start it again and do AC-11. Set it back to `mock`.

Take a screenshot of `/documents/2` with the row panel open, and of `/funds/FA` with the graph. Put them in the pull request.

### 8.3 Real data (AC-12, AC-13, AC-15)

CAUTION: `docker compose down -v` deletes the local database and the object storage. Use it only if you do not need that data.

1. Start the stack with an empty database and do AC-15:

   ```bash
   docker compose up -d --build --wait
   curl -fsS http://localhost:3000 > /dev/null && echo OK
   ```

2. Load the corpus. Run this from `backend/`:

   ```bash
   uv run python -m scripts.ingest_corpus
   ```

3. Open `http://localhost:3000` and do AC-12. Open the network panel of the browser. Make sure that no request goes to port 8000.
4. Stop the API (`docker compose stop api`) and do AC-13. Start it again (`docker compose start api`).

### 8.4 Scope (AC-16)

```bash
git diff --stat main...
```

## 9. Pull request

- **Title:** `feat: add the documents, review and exposure screens with mock and real data`
- **Description:** use the sections of `.github/pull_request_template.md`. Include:
  - a list of the requirements and the result of each acceptance check;
  - the two screenshots of 8.2;
  - a table of the features that use mock data now, and the backend endpoint that each feature waits for;
  - a note that the contracts in REQ-10 to REQ-12 are provisional.
- **Reviewers:** Mehmet Akif Çavuş and Yusuf Eren Nalbant.

## 10. Constraints

- Do not push to `main`. Work only on the branch that you got.
- Do not change a file in `backend/`.
- Do not call the backend from the browser.
- Do not add a library that this spec does not name, except packages that a named library needs.
- Do not put a PDF in `frontend/`. The mock PDF comes from `MOCK_PDF_DIR`.
- Keep the pull request to the files in section 3.1.
