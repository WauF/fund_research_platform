# SPEC-0002: Update the data contract (TL values, total-basis weights, current read path)

| Item | Value |
| :--- | :--- |
| Status | Ready for implementation |
| Owner | Ahmet Emre Kurt (owner of `docs/veri-sozlesmesi.md`) |
| Branch | The branch that the owner creates from the current `main` (suggested name: `docs/contract-update`) |
| Approvals | 3 (Ahmet Emre, Mehmet Akif, Yusuf Eren), because `backend/schemas/` changes |
| Language | ASD-STE100 Simplified Technical English. The repository documents stay in Turkish. |

## 0. How to use this spec

1. Read all of this spec before you change a file.
2. Do only the work that this spec gives.
3. If a step in this spec is not possible or is wrong, stop. Report the problem. Do not find a different solution.
4. The owner gives you a branch that starts from the current `main`. Work only on that branch. Do not create a different branch. Do not fetch or pull.
5. Write the identifiers (`REQ-nn`, `AC-nn`) in the pull request description.
6. Write all repository text in Turkish, as the current documents. This spec gives the necessary Turkish sentences. Use them as they are.
7. Do not change this file.

## 1. Purpose

`docs/veri-sozlesmesi.md` is the shared reference for the data of all three packages. Since it was written, the code changed and one rule was found to be wrong. This spec makes the contract agree with the code on `main` again.

There are four changes:

1. **Currency of `value` (wrong rule).** The contract says that `value` is in the unit of `currency`. This is not true. The value column of a KAP report is always TL. A new decision note, 0010, records the correct rule.
2. **Weight basis.** All stored records now use `weight_basis = total` (FTD), from decision 0009 (#17, #22). The contract still shows `portfolio`.
3. **Write path.** Package A now writes through `ingest_baseline()` and `ingest_llm()` (#18, #22). The contract shows only a direct call to `save_extraction_run()`.
4. **Read path.** `build_graph()` now accepts database rows and gives `lookthrough_ready` and `review_rows` (#25). The contract does not show this.

## 2. Background (facts on `main` at commit `954a98c`)

### 2.1 Currency of `value`

- ECA, row `APP US EQUITY`: `currency = USD`, 500 shares, price 299,890900 USD.
  - In USD, this is about 149.945 USD.
  - The stored `value` is `7336875.85`. This is the TL amount that the report prints.
- The sum of the row values of ECA (309.531.935,41) agrees with the TL portfolio value (309.532.010,24). This shows that all values are in TL.
- Every non-TRY row that the baseline reads is the same: 34 USD and 5 EUR rows in the standard-template reports. (#26 also reads 1 CAD row, which `main` reads as TRY.)
- Mehmet Akif Çavuş found this problem and wrote it in #26.
- The validation sums and the weights are correct, because they use TL. Only the text of the contract and the description of `Holding.value` are wrong.

### 2.2 Weight basis

- Decision 0009: validation uses the weights that the report prints (usually FPD). Then the records are converted to FTD (`weight_basis = total`) and stored.
- `backend/extraction/weights.py` does the conversion for the baseline and for the LLM.
- Example: IRF, row BGP. The FPD weight is `0.1202`. The stored FTD weight is `0.1059`.
- `build_graph()` refuses a graph with more than one weight basis.

### 2.3 Write path

- `backend/extraction/ingest.py` has `ingest_baseline()` and `ingest_llm()`. Both validate, convert to FTD and call `save_extraction_run()`.
- `BASELINE_MODEL = "baseline"`.

### 2.4 Read path

- `build_graph()` in `backend/exposure/graph.py` accepts `Holding` objects, mappings and `HoldingRow` database rows.
- The graph and `LookThroughResult` have `weight_basis`, `lookthrough_ready`, `review_rows` and `warnings`.
- `lookthrough_ready` is true only when the basis is `total` and no row needs review.
- Cash and deposit rows use the node `CASH:<currency>`, for example `CASH:TRY` and `CASH:USD`.

## 3. Scope

### 3.1 In scope

- `docs/decisions/0010-deger-para-birimi.md` (new file)
- `docs/veri-sozlesmesi.md`
- `backend/schemas/holding.py`: only the `description` text of three fields (REQ-04)
- `docs/notes/veri-bulgulari.md`: only §5.13, and only if #26 is merged (REQ-12)

### 3.2 Out of scope

- A change to a type, a constraint, a default or a field name in `backend/schemas/holding.py`.
- Models, migrations and the database.
- API code. The rename of `app.extractions._to_schema` is a different task.
- Decision note 0009. Its status is "önerildi". Its owner (Mehmet Akif) must change it. Write this in the pull request as a follow-up.
- Conversion of values to the instrument currency.

## 4. Definitions

| Term | Meaning |
| :--- | :--- |
| Valuation currency | The currency in which the report gives its values. For all KAP reports in the corpus, this is TL (`TRY`). |
| Instrument currency | The currency of the security itself, as the report prints it (for example `USD` for `APP US EQUITY`). |
| FPD | Fon portföy değeri. Weight base: the portfolio value. `weight_basis = portfolio`. |
| FTD | Fon toplam değeri. Weight base: the total value of the fund. `weight_basis = total`. |

## 5. Requirements

### 5.1 Decision note 0010

- **REQ-01:** Create `docs/decisions/0010-deger-para-birimi.md` from `docs/decisions/0000-template.md`. Use these values:
  - Title: `# 0010 — value alanı TL'dir; currency varlığın para birimidir`
  - Tarih: the day of the commit.
  - Durum: `önerildi (3 onay bekleniyor)`
  - Karar verenler: `Ahmet Emre Kurt`
- **REQ-02:** The note must contain these parts:
  - **Bağlam:** the facts of section 2.1, with the ECA example and its numbers. Write that Mehmet Akif found the problem in #26.
  - **Karar:** use these sentences:
    - "`Holding.value` ve `ReportSummary` tutarları raporun değerleme para birimindedir. KAP raporlarında bu her zaman TL'dir."
    - "`Holding.currency` varlığın kendi para birimidir; `value`'nun birimi değildir."
    - "Değerler varlığın para birimine çevrilmez."
  - **Değerlendirilen seçenekler:** three options:
    - A — değerleri varlığın para birimine çevirmek: toplamlar bozulur, kur her satırda basılı değil.
    - B — ayrı bir `value_native` alanı eklemek: şema ve migration değişir; ihtiyaç olursa sonra yapılabilir.
    - C — `value` TL kalır, metin düzeltilir: kod değişmez. **Seçildi.**
  - **Sonuçları:** döviz riski `currency` alanından okunur; tutarlar TL olarak toplanır; yeni bir şablon TL dışında değer basarsa bu karar yeniden açılır.

### 5.2 Schema descriptions (`backend/schemas/holding.py`)

- **REQ-03:** Change only the `description` text of the fields below. Do not change a type, a pattern, a default or a validator.
- **REQ-04:** Use these descriptions:

  | Field | New `description` |
  | :--- | :--- |
  | `Holding.value` | `"Total value of the row in the report's valuation currency (TL), not in currency; negative if short (decision 0010)"` |
  | `Holding.currency` | `"Currency of the instrument as printed (ISO 4217); value is in TL, not in this currency"` |
  | `ReportSummary.currency` | `"Valuation currency of the report; TRY for every KAP report so far"` |

  `Holding.currency` and `ReportSummary.currency` do not have a `description` now. Add it to the existing `Field(...)` call.

### 5.3 Contract text (`docs/veri-sozlesmesi.md`)

- **REQ-05 (§2, currency):** Replace the row "**Para birimi her satırda**" with this row:

  ```
  | **`value` her zaman TL** | KAP raporlarının değer sütunu TL'dir; dövizli satırlarda da `value` TL tutar. `currency` varlığın kendi para birimidir (ör. ECA `APP US EQUITY`: `currency = USD`, `value` = 7.336.875,85 TL). Karar [0010](decisions/0010-deger-para-birimi.md). |
  ```

- **REQ-06 (§2, weights):** Replace the row "**Ağırlık toplamı 1 olmak zorunda değil**" with this row:

  ```
  | **Saklanan ağırlıklar FTD (`weight_basis = total`)** | Doğrulama raporun bastığı oranla (genelde FPD) yapılır, kayıtlar sonra FTD'ye çevrilip saklanır ([0009](decisions/0009-agirlik-tabani-ftd.md), `extraction/weights.py`). Baseline ve LLM aynı dönüşümü kullanır. Bu yüzden ağırlıkların toplamı 1 değildir. |
  ```

- **REQ-07 (§3.2 and §3.3):** Change these table cells:

  | Table row | Column "Kural" (new text) | Column "Örnek" (new text) |
  | :--- | :--- | :--- |
  | §3.2 `value` | `TL cinsinden toplam değer, dövizli satırda da (karar 0010)` | do not change |
  | §3.2 `currency` | `Varlığın para birimi, ISO 4217; value'nun birimi değil` | do not change |
  | §3.2 `weight` | do not change | `"0.1059"` |
  | §3.2 `weight_basis` | `Saklanan kayıtlarda her zaman total (karar 0009)` | `"total"` |
  | §3.3 `currency` | `Raporun değerleme para birimi; şimdiye kadar hep TRY` | do not change |

- **REQ-08 (§3.4):** Under the enum table, add this sentence: "Saklanan kayıtlarda `weight_basis` her zaman `total`'dır. `portfolio` ve `unknown` yalnızca dönüşümden önce görülür; dönüştürülemeyen bir run `needs_review` olur."
- **REQ-09 (§4, write path):** Before the current code example, add a paragraph and an example:
  - The paragraph: "Standart yol `extraction/ingest.py`'dir: `ingest_baseline()` ve `ingest_llm()` doğrular, FTD'ye çevirir ve `save_extraction_run()`'ı çağırır. `save_extraction_run()`'ı doğrudan yalnızca yeni bir çıkarıcı yazarken kullan."
  - The example: a call to `ingest_baseline(session, document_id=..., pages=pages, meta=meta)`. Copy the signature from `backend/extraction/ingest.py`. Do not guess it.
  - Keep the current example under it, with the title "Yeni bir çıkarıcı için".
- **REQ-10 (§5, read path):** Replace the code example and add three bullets:
  - The new example:

    ```python
    from exposure.graph import build_graph
    from exposure.lookthrough import look_through
    from storage.extractions import latest_run, list_holdings

    run = latest_run(session, document_id, only_ok=True)
    rows = list_holdings(session, run.id) if run else []
    graph = build_graph(rows)          # HoldingRow satırları doğrudan verilebilir
    ```

  - Bullet: "`build_graph()` tek grafta birden fazla `weight_basis` görürse hata verir."
  - Bullet: "Sonuçtaki `lookthrough_ready` yalnızca taban `total` ve inceleme bekleyen satır yoksa `true`'dur. `false` ise `review_rows` ve `warnings` alanlarına bak; sonucu kullanıcıya hazır diye gösterme."
  - Bullet: "Nakit ve mevduat `CASH:<currency>` düğümünde toplanır (ör. `CASH:TRY`, `CASH:USD`)."
  - Before you write the example, make sure that `look_through` and the fields exist on `main` with these names. If a name is different, use the name on `main`.
- **REQ-11 (§6, example response):** Replace the example JSON with a real response, as section 7 step 5 tells. In the new example, the BGP row must show `"weight": "0.1059"` and `"weight_basis": "total"`.
- **REQ-12 (§8, open topics):**
  - Remove the row "`weight_basis` ve look-through". Decision 0009 closes it.
  - Remove the row "Nakit/mevduatın para birimi". #25 closes it (`CASH:<currency>`).
  - Do not change the other rows.
  - If #26 is merged, change §5.13 in `docs/notes/veri-bulgulari.md`: write that decision 0010 closes it, with the date. Do not delete the item. Strike through the old text, as the rule of that file tells. If #26 is not merged, do not touch that file. Write this in the pull request.
- **REQ-13:** The change must not touch a file outside section 3.1.

## 6. Acceptance criteria

| ID | Condition | Action | Expected result | Requirement |
| :--- | :--- | :--- | :--- | :--- |
| AC-01 | The branch is ready | Run the first command of 8.1 | No result. | REQ-05, REQ-07 |
| AC-02 | The branch is ready | Run the second command of 8.1 | No result in §3.2 or §6. | REQ-07, REQ-11 |
| AC-03 | The branch is ready | Run `uv run pytest` in `backend/` | All tests pass, with the same count as on `main`. | REQ-03 |
| AC-04 | The branch is ready | Run `uv run pytest tests/test_migrations.py` in `backend/` | Pass. A description change gives no model difference. | REQ-03 |
| AC-05 | The branch is ready | Print the OpenAPI description of `Holding.value` (8.3) | It shows the new text of REQ-04. | REQ-04 |
| AC-06 | The branch is ready | Compare the §6 example with the output of section 7 step 5 | The values, the weight and the basis are the same. | REQ-11 |
| AC-07 | The branch is ready | Run `git diff --stat main...` | Only the files in section 3.1 changed. | REQ-13 |
| AC-08 | The pull request is open | Look at the reviews | Three approvals. | Approvals |

## 7. Implementation procedure

1. Read the current files: `docs/veri-sozlesmesi.md`, `backend/schemas/holding.py`, `backend/extraction/ingest.py`, `backend/exposure/graph.py`, `backend/exposure/lookthrough.py` and `docs/decisions/0009-agirlik-tabani-ftd.md`.
2. Do a check of the facts in section 2 on the current `main`. If a fact is not true now, stop and report it.
3. Write decision note 0010 (REQ-01, REQ-02).
4. Change the three descriptions in `backend/schemas/holding.py` (REQ-03, REQ-04).
5. Make the real example for §6 (REQ-11). Run this from `backend/`:

   ```bash
   uv run python - <<'EOF'
   import json
   from fastapi.testclient import TestClient
   from sqlalchemy import create_engine
   from sqlalchemy.orm import sessionmaker
   from sqlalchemy.pool import StaticPool
   from app.main import app
   from extraction.ingest import ingest_baseline
   from storage import documents
   from storage.db import Base, get_session
   from tests.extraction.test_baseline import IRF_META, IRF_PAGES

   engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
   Base.metadata.create_all(engine)
   factory = sessionmaker(engine)

   def session():
       with factory() as s:
           yield s

   app.dependency_overrides[get_session] = session
   with factory() as s:
       doc, _ = documents.add_document(
           s, sha256="60185d8b4c490d231133a0360b40d7bc7811a905aa7883e5f913a786ca7db7f7",
           original_filename="IRF_2026-09.pdf", size_bytes=83406,
           storage_key="pdfs/60185d8b4c490d231133a0360b40d7bc7811a905aa7883e5f913a786ca7db7f7.pdf")
       document_id = doc.id
       ingest_baseline(s, document_id=document_id, pages=IRF_PAGES, meta=IRF_META)
   body = TestClient(app).get(f"/documents/{document_id}/holdings").json()
   body["holdings"] = [h for h in body["holdings"] if h["held_fund_code"] == "BGP"]
   print(json.dumps(body, ensure_ascii=False, indent=2))
   EOF
   ```

   Put the output in §6. Keep only the BGP holding, as the current example does. Keep the text "(kısaltılmış)".
6. Change `docs/veri-sozlesmesi.md` (REQ-05 to REQ-12).
7. Do REQ-12 for `docs/notes/veri-bulgulari.md` only if #26 is merged.
8. Do the verification procedure (section 8).
9. Make one commit. Use this message title: `docs: correct the data contract (values in TL, FTD weights) and add decision 0010`.
10. Push the branch and open the pull request (section 9).

## 8. Verification procedure

### 8.1 Text checks (AC-01, AC-02)

```bash
grep -n 'currency` cinsinden' docs/veri-sozlesmesi.md
grep -n '"portfolio"' docs/veri-sozlesmesi.md
```

The first command must give no result. The second command must give no result in §3.2 or §6.

### 8.2 Tests (AC-03, AC-04)

```bash
cd backend
uv run ruff check .
uv run ruff format --check .
uv run pytest
uv run pytest tests/test_migrations.py
cd ..
uvx pre-commit run --all-files
```

### 8.3 OpenAPI (AC-05)

```bash
cd backend
uv run python -c "from app.main import app; print(app.openapi()['components']['schemas']['Holding']['properties']['value']['description'])"
cd ..
```

The output must be the text of REQ-04 for `Holding.value`.

### 8.4 Scope (AC-07)

```bash
git diff --stat main...
```

Only the files in section 3.1 can show.

## 9. Pull request

- **Title:** the same as the commit title (step 9 of section 7).
- **Description:** use the sections of `.github/pull_request_template.md`. Include:
  - a list of the requirements (`REQ-01` to `REQ-13`) and the result of each acceptance check;
  - a sentence that Mehmet Akif Çavuş found the currency problem in #26;
  - a note that `backend/schemas/` changed, so the pull request needs three approvals, but only descriptions changed: no type, no database and no migration change;
  - a follow-up for Mehmet Akif: change the status of decision 0009 to "kabul edildi";
  - the state of REQ-12 for `veri-bulgulari.md` (done, or not done because #26 is not merged).
- **Reviewers:** Mehmet Akif Çavuş and Yusuf Eren Nalbant.

## 10. Constraints

- Do not push to `main`. Work only on the branch that you got.
- Do not change a type, a constraint or a field name in the schema.
- Do not write a migration.
- Keep the pull request to the files in section 3.1.
