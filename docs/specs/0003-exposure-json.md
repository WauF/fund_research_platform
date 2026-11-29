# SPEC-0003: Define the Exposure JSON format (API response of look-through)

| Item | Value |
| :--- | :--- |
| Status | Ready for implementation |
| Owner | Ahmet Emre Kurt (Package C: API and screens) |
| Reviewer of the engine side | Yusuf Eren Nalbant (Package B: `backend/exposure/`) |
| Branch | The branch that the owner creates from the current `main` (suggested name: `feat/exposure-json`) |
| Depends on | SPEC-0002 must be merged first, because both change `docs/veri-sozlesmesi.md` |
| Language | ASD-STE100 Simplified Technical English. The repository documents stay in Turkish. |

## 0. How to use this spec

1. Read all of this spec before you change a file.
2. Do only the work that this spec gives.
3. If a step in this spec is not possible or is wrong, stop. Report the problem. Do not find a different solution.
4. The owner gives you a branch that starts from the current `main`. Work only on that branch. Do not create a different branch. Do not fetch or pull.
5. Write the identifiers (`REQ-nn`, `AC-nn`) in the pull request description.
6. Write the decision note and the contract text in Turkish. Write code, docstrings and tests in English, as the rest of `backend/`.
7. Do not change this file.

## 1. Purpose

The look-through engine of Package B gives a Python object, `LookThroughResult`. The API and the screens need a stable JSON format. This spec defines that format, which this spec calls the "Exposure JSON".

This spec gives:

1. Pydantic response models for the Exposure JSON.
2. One pure function that converts the engine result to these models.
3. A decision note and a section in the data contract.

This spec does not give an API endpoint. A different spec adds `GET /funds/{code}/exposure`. That endpoint will use the function of this spec.

## 2. Background (facts on `main` at commit `954a98c`)

### 2.1 Ownership

- Package C owns the API format and the screens. Package B owns the engine.
- The conversion function is in Package C. The engine does not change.
- The sprint plan gives "Exposure JSON formatı taslağı" to Package B, with a review by Package C. With this spec, Package C writes the format and Package B reviews it.

### 2.2 The engine

- `exposure.graph.build_graph(holdings)` makes a `networkx.DiGraph`.
  - It accepts `Holding` objects, mappings and `HoldingRow` database rows.
  - It refuses more than one `weight_basis`.
  - The graph attributes are `weight_basis`, `lookthrough_ready`, `review_rows`, `weight_basis_warning` and `review_warning`.
- `exposure.lookthrough.look_through(graph, root, top_k_paths=5, cutoff=0.0005)` gives `LookThroughResult`. Its fields are:

  | Field | Type | Meaning |
  | :--- | :--- | :--- |
  | `root` | `str` | Root node key, for example `FUND:IRF` |
  | `exposures` | `dict[str, float]` | Leaf key → weight in the root. An unresolved or cut-off fund has the key `UNRESOLVED:FUND:<code>`. |
  | `contributions` | `dict[str, list[tuple[list[str], float]]]` | Leaf key → the largest paths. A path is a list of node keys, from the root to the leaf. |
  | `unresolved` | `dict[str, float]` | `FUND:<code>` → weight. The fund has no report. |
  | `cut_off` | `dict[str, float]` | `FUND:<code>` → weight. The path weight is less than `cutoff`. |
  | `coverage` | `float` | 1 − (unresolved + cut-off) / gross total |
  | `report_dates` | `dict[str, str \| None]` | Fund code (no `FUND:` prefix) → `period_end` |
  | `reference_date` | `str \| None` | `period_end` of the root |
  | `max_date_gap_days` | `int \| None` | Largest difference from the reference date |
  | `cycles` | `list[list[str]]` | Cycles of fund nodes. The engine continues through a convergent cycle. |
  | `total` | `float` | Sum of all exposures |
  | `weight_basis` | `str \| None` | `total`, `portfolio` or `unknown` |
  | `lookthrough_ready` | `bool` | True only if the basis is `total` and no row needs review |
  | `review_rows` | `list[tuple[str, str, int]]` | `(fund_code, period_end, row_no)` of rows that need review |
  | `warnings` | `list[str]` | Turkish warning texts |

- Node keys: `FUND:<code>`, `ISIN:<isin>`, `CASH:<currency>`, `NAME:<NORMALIZED NAME>`.
- `exposure.graph.node_key(holding)` gives the node key of one holding.
- The graph does not keep `asset_type`, `isin` or `currency` on a node. The conversion function must get them from the holdings.

### 2.3 Results on the fixtures

These values come from `look_through` on `main` (`top_k_paths=2`). The fixtures use `weight_basis = portfolio`, so `lookthrough_ready` is false.

| Fixture | Exposures | Other |
| :--- | :--- | :--- |
| `slide8.json` | `ISIN:TRAASELS91H2` 0.5, `ISIN:TRATUPRS91E8` 0.204, `NAME:TR DEVLET TAHVILI` 0.168, `CASH:TRY` 0.1, `UNRESOLVED:FUND:FD` 0.028 | `coverage` 0.972, `unresolved` `FUND:FD` |
| `cycle.json` | `ISIN:TRAASELS91H2` 0.5008, `NAME:TR DEVLET TAHVILI` 0.4989, `UNRESOLVED:FUND:FB` 0.0003 | `cycles` `[[FUND:FB, FUND:FC, FUND:FB]]`, `cut_off` `FUND:FB` |
| `unresolved.json` | `ISIN:TRAASELS91H2` 0.5, `UNRESOLVED:FUND:FX` 0.5 | `coverage` 0.5 |

## 3. Scope

### 3.1 In scope

- `backend/app/exposure_format.py` (new): the response models and the conversion function.
- `backend/tests/test_exposure_format.py` (new): the tests.
- `docs/decisions/0012-exposure-json.md` (new).
- `docs/veri-sozlesmesi.md`: one new section and one row in §8.

### 3.2 Out of scope

- An API endpoint. The router and `app/main.py` do not change.
- The selection of the run for each fund. The caller gives the inputs (REQ-08).
- Any file in `backend/exposure/`. If the engine does not give a necessary value, stop and report it.
- HHI, overlap and the matrix comparison (`exposure/analytics.py`). A later version can add them.
- The database and the migrations.
- The frontend.

## 4. Definitions

| Term | Meaning |
| :--- | :--- |
| Exposure JSON | The JSON that this spec defines. |
| Leaf | An end node of the look-through: an asset, cash, or a fund that the engine did not open. |
| Asset leaf | A leaf that is a security or cash. |
| Unresolved fund | A fund in the graph that has no report. |
| Cut-off fund | A fund that the engine did not open, because its path weight is less than `cutoff`. |
| Path | The list of nodes from the root fund to a leaf. |

## 5. Requirements

### 5.1 General rules

- **REQ-01:** The conversion function must be pure. It must not read the database, files or the network. It must not change its inputs.
- **REQ-02:** All weights in the Exposure JSON must be JSON numbers (not strings), rounded to 10 decimal places.
  - Reason: these values are calculated, not printed. Rounding removes float noise (for example `0.028000000000000004`).
  - This is different from the holdings API, which gives printed values as strings. Write this difference in the contract (REQ-14).
- **REQ-03:** Fund codes in the Exposure JSON must not have the `FUND:` prefix. Node keys (`key`, `path`, `graph`) keep their prefixes, and `UNRESOLVED:` is never used.
- **REQ-04:** All lists must have a stable order, so that the same input always gives the same JSON:
  - `exposures`: by absolute weight, largest first, then by `key`;
  - `paths`: by absolute weight, largest first, then by the path;
  - all other lists: by their first field, then by the next fields.

### 5.2 Response models (`backend/app/exposure_format.py`)

- **REQ-05:** Define these Pydantic models. Use `ConfigDict(extra="forbid")` on each model.

  ```
  ExposureResponse
    root_fund: str                         # "IRF"
    reference_date: date | None
    weight_basis: WeightBasis | None       # from schemas.holding
    status: Literal["ready", "not_ready"]  # "ready" if lookthrough_ready
    params: ExposureParams
    inputs: list[ExposureInput]
    total: float
    coverage: float
    max_date_gap_days: int | None
    exposures: list[Exposure]
    unresolved: list[UnresolvedFund]
    review_rows: list[ReviewRowOut]
    cycles: list[list[str]]                # fund codes, no prefix; first code repeated at the end
    warnings: list[str]
    graph: ExposureGraph | None            # only if include_graph is true

  ExposureParams
    cutoff: float
    top_k_paths: int

  ExposureInput
    fund_code: str
    period_end: date | None                # from report_dates; None if the fund has no report
    extraction_run_id: UUID | None         # from the caller; None if the caller does not give it
    document_id: int | None                # from the caller

  Exposure
    key: str                               # node key, e.g. "ISIN:TRAASELS91H2", "FUND:FD"
    kind: Literal["asset", "unresolved", "cut_off"]
    label: str
    asset_type: AssetType | None           # from schemas.holding
    isin: str | None
    fund_code: str | None                  # set for a fund leaf
    currency: str | None
    weight: float
    paths: list[ExposurePath]

  ExposurePath
    path: list[str]                        # node keys, root first, leaf last
    weight: float

  UnresolvedFund
    fund_code: str
    weight: float
    reason: Literal["no_report", "below_cutoff"]

  ReviewRowOut
    fund_code: str
    period_end: date
    row_no: int

  ExposureGraph
    nodes: list[GraphNode]
    edges: list[GraphEdge]

  GraphNode
    key: str
    kind: Literal["fund", "leaf"]
    label: str
    unresolved: bool

  GraphEdge
    source: str
    target: str
    weight: float                          # the summed weight of the edge in the graph
  ```

### 5.3 Conversion function

- **REQ-06:** Define this function in the same module:

  ```python
  def to_exposure_response(
      result: LookThroughResult,
      graph: nx.DiGraph,
      holdings: Sequence[HoldingInput],
      *,
      cutoff: float,
      top_k_paths: int,
      runs: Mapping[str, RunRef] | None = None,
      include_graph: bool = False,
  ) -> ExposureResponse:
  ```

  - `holdings` are the same holdings that made `graph`.
  - `cutoff` and `top_k_paths` are the values that the caller gave to `look_through`.
  - `RunRef` is a small frozen dataclass in this module with `extraction_run_id: UUID` and `document_id: int`. The key of `runs` is the fund code.
- **REQ-07 (exposures):** Make one `Exposure` for each key in `result.exposures`:
  - Remove a leading `UNRESOLVED:` from the key.
  - `kind`:
    - `unresolved` if the fund is in `result.unresolved`;
    - else `cut_off` if the fund is in `result.cut_off`;
    - else `asset`.
  - `paths`: from `result.contributions` for the original key, with the weights rounded (REQ-02).
  - `label`, `asset_type`, `isin`, `currency` (REQ-09).
- **REQ-08 (inputs):** Make one `ExposureInput` for each fund code in `result.report_dates`. Take `extraction_run_id` and `document_id` from `runs` if the fund code is in it. Else use `None` for both.
- **REQ-09 (leaf attributes):** For each exposure key, find the holdings whose `node_key(holding)` is equal to the key. Sort them by `(fund_code, period_end, row_no)` and use the first one:
  - `label`: its `name`. A `FUND:` key with no holding uses the fund code.
  - `asset_type`: its `asset_type`. For a `CASH:` key, always use `cash`, because cash and deposits share the node.
  - `isin`: its `isin`.
  - `currency`: its `currency`.
  - `fund_code`: the code of a `FUND:` key. `None` for other keys.
- **REQ-10 (unresolved):** Make one `UnresolvedFund` for each item in `result.unresolved` (`reason = "no_report"`) and in `result.cut_off` (`reason = "below_cutoff"`). Remove the `FUND:` prefix.
- **REQ-11 (other fields):**
  - `root_fund`: `result.root` without `FUND:`.
  - `reference_date`, `max_date_gap_days`, `total`, `coverage`, `warnings`: from `result`. Round `total` and `coverage` (REQ-02).
  - `status`: `"ready"` if `result.lookthrough_ready` is true, else `"not_ready"`.
  - `review_rows`: from `result.review_rows`.
  - `cycles`: from `result.cycles`, with the `FUND:` prefix removed.
  - `params`: from the arguments.
- **REQ-12 (graph):** If `include_graph` is true, give all nodes and edges that the root can reach, with their attributes from `graph`. If it is false, `graph` must be `None`.
- **REQ-13:** The function must raise `ValueError` if `holdings` is empty or if `result.root` is not in `graph`.

### 5.4 Documentation

- **REQ-14:** Create `docs/decisions/0012-exposure-json.md` from `docs/decisions/0000-template.md`:
  - Title: `# 0012 — Exposure JSON formatı`
  - Durum: `önerildi (Paket B'nin onayı bekleniyor)`
  - Karar verenler: `Ahmet Emre Kurt`
  - Bağlam: section 2.1 and the problem: the engine gives a Python object, the API and the screens need a stable format.
  - Karar: the format belongs to Package C; the engine does not change; the conversion is in `app/exposure_format.py`; the rules REQ-02, REQ-03 and REQ-04 in short Turkish sentences.
  - Değerlendirilen seçenekler:
    - A — motorun sonucunu olduğu gibi JSON'a çevirmek: alan adları ve önekler motorun iç yapısına bağlı kalır.
    - B — motoru API formatına göre değiştirmek: Paket B'nin kodu API'ye bağımlı olur.
    - C — Paket C'de bir dönüştürme katmanı. **Seçildi.**
  - Sonuçları: a new field in the engine does not change the API; a new field in the API needs only a change in `app/exposure_format.py`.
  - An example: the JSON of AC-02, short (two exposures and one path each are enough).
- **REQ-15:** In `docs/veri-sozlesmesi.md`:
  - Add a new section after §6: `## 6a. Exposure JSON`. Give a table of the top-level fields of `ExposureResponse` with one line for each, and a link to decision 0012.
  - Write that weights here are JSON numbers, not strings (REQ-02).
  - In §8, remove the row "Exposure JSON formatı". Decision 0012 closes it.
- **REQ-16:** The change must not touch a file outside section 3.1.

## 6. Acceptance criteria

All tests are in `backend/tests/test_exposure_format.py`.

For tests that need `lookthrough_ready = true`, load a fixture and set `weight_basis = "total"` on each holding before `build_graph`. Do this in a helper in the test file. Do not change the fixture files.

| ID | Condition | Action | Expected result | Requirement |
| :--- | :--- | :--- | :--- | :--- |
| AC-01 | `slide8.json`, basis `portfolio` | Convert | `status = "not_ready"`, a warning about FPD in `warnings` | REQ-11 |
| AC-02 | `slide8.json`, basis set to `total` | Convert | `status = "ready"`; exposures in this order: `ISIN:TRAASELS91H2` 0.5, `ISIN:TRATUPRS91E8` 0.204, `NAME:TR DEVLET TAHVILI` 0.168, `CASH:TRY` 0.1, `FUND:FD` 0.028 | REQ-04, REQ-07 |
| AC-03 | As AC-02 | Look at `FUND:FD` | `kind = "unresolved"`, `fund_code = "FD"`, weight `0.028` (not `0.028000000000000004`); `unresolved` has `{FD, 0.028, no_report}` | REQ-02, REQ-07, REQ-10 |
| AC-04 | As AC-02 | Look at `CASH:TRY` | `asset_type = "cash"`, `currency = "TRY"` | REQ-09 |
| AC-05 | As AC-02 | Look at `ISIN:TRAASELS91H2` | Two paths, the direct path first; the sum of the path weights is 0.5 | REQ-04, REQ-07 |
| AC-06 | `cycle.json`, basis `total` | Convert | `cycles = [["FB", "FC", "FB"]]`; `FUND:FB` has `kind = "cut_off"`; `unresolved` has `reason = "below_cutoff"` | REQ-07, REQ-10, REQ-11 |
| AC-07 | `unresolved.json`, basis `total` | Convert | `coverage = 0.5`; `inputs` has `FX` with `period_end = None` | REQ-08 |
| AC-08 | As AC-02, with `runs` for `FA` | Convert | The `FA` input has the given `extraction_run_id` and `document_id`; the others have `None` | REQ-08 |
| AC-09 | As AC-02 | Convert two times | The two JSON texts are equal | REQ-04 |
| AC-10 | As AC-02 | Convert with `include_graph=False`, then with `True` | `graph is None`; then nodes and edges are present, and no node starts with `UNRESOLVED:` | REQ-03, REQ-12 |
| AC-11 | As AC-02 | Serialize with `model_dump_json()` | No key or fund code in `root_fund`, `inputs`, `unresolved`, `review_rows` or `cycles` starts with `FUND:` | REQ-03 |
| AC-12 | The `result` and `graph` of AC-02, but `holdings = []` | Convert | `ValueError` | REQ-13 |
| AC-13 | The real IRF report, saved with `ingest_baseline` and read back with `list_holdings` (as in `tests/extraction/test_boundaries.py`) | Build the graph from the rows, run `look_through`, convert | `weight_basis = "total"`; 20 items in `unresolved` with `no_report` (IRF's sub-funds have no report in this graph) | REQ-06, REQ-10 |
| AC-14 | Any input | Convert, then change nothing | The inputs did not change (compare `result` and `holdings` before and after) | REQ-01 |
| AC-15 | The branch is ready | Run the full suite, ruff and pre-commit | All pass | — |
| AC-16 | The branch is ready | Run `git diff --stat main...` | Only the files in section 3.1 | REQ-16 |

## 7. Implementation procedure

1. Make sure that SPEC-0002 is merged on `main`. If it is not, stop and report.
2. Read these files: `backend/exposure/graph.py`, `backend/exposure/lookthrough.py`, `backend/schemas/holding.py`, `backend/app/extractions.py`, `backend/tests/extraction/test_boundaries.py`, `docs/veri-sozlesmesi.md`.
3. Do a check of the facts in section 2.2 and section 2.3 on the current `main`. If a field name or a value is different, stop and report it.
4. Write `backend/app/exposure_format.py` (REQ-01 to REQ-13).
5. Write `backend/tests/test_exposure_format.py` (AC-01 to AC-14).
6. Run the tests. Correct the code until all tests pass. Do not change a test to make it pass if the test agrees with this spec.
7. Make the example for decision 0012. Run the conversion of AC-02 and print `model_dump_json(indent=2)`. Make it short, as REQ-14 tells.
8. Write decision note 0012 (REQ-14).
9. Change `docs/veri-sozlesmesi.md` (REQ-15).
10. Do the verification procedure (section 8).
11. Make one commit. Use this message title: `feat: define the Exposure JSON format and convert look-through results to it`.
12. Push the branch and open the pull request (section 9).

## 8. Verification procedure

### 8.1 Tests and lint

```bash
cd backend
uv run ruff check .
uv run ruff format --check .
uv run pytest tests/test_exposure_format.py -v
uv run pytest
cd ..
uvx pre-commit run --all-files
```

### 8.2 Engine unchanged

```bash
git diff --stat main... -- backend/exposure
```

There must be no output.

### 8.3 Scope

```bash
git diff --stat main...
```

Only the files in section 3.1 can show.

## 9. Pull request

- **Title:** the same as the commit title (step 11 of section 7).
- **Description:** use the sections of `.github/pull_request_template.md`. Include:
  - a list of the requirements (`REQ-01` to `REQ-16`) and the result of each acceptance check;
  - the short example JSON;
  - a sentence for Yusuf Eren: the engine does not change; please make sure that the conversion uses the fields of `LookThroughResult` correctly, and approve decision 0012;
  - a note that this closes the item "Exposure JSON formatı taslağı" of the sprint plan for Package B, after his review.
- **Reviewers:** Yusuf Eren Nalbant (required) and Mehmet Akif Çavuş.

## 10. Constraints

- Do not push to `main`. Work only on the branch that you got.
- Do not change a file in `backend/exposure/`.
- Do not change the fixture files in `backend/tests/fixtures/`.
- Do not add an endpoint.
- Keep the pull request to the files in section 3.1.
