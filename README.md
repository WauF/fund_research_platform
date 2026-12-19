# Fund Research & Exposure Platform

CSE 496 bitirme projesi — Gebze Teknik Üniversitesi.
KAP'ta yayımlanan fon portföy raporlarını (PDF) yapılandırılmış `Holding` kayıtlarına çevirir ve
fon-içinde-fon yapılarında **look-through** ile gerçek varlık maruziyetini hesaplar.

**Ekip:** Mehmet Akif Çavuş · Ahmet Emre Kurt · Yusuf Eren Nalbant
**Danışman:** Fatih Özhamaratlı

## Repo yapısı

```
backend/            Python 3.12 (uv)
  app/              FastAPI uygulaması                                  — Paket C
  storage/          SeaweedFS (S3) + DB repository katmanı               — Paket C
  migrations/       Alembic veritabanı migration'ları                    — Paket C
  schemas/          Ortak Pydantic şemaları                              — ortak (3 onay)
  extraction/       PDF → Holding: kural tabanlı baseline, LLM, doğrulama — Paket A
  research/         Fon kodundan KAP keşfi ve tam zincir                 — Paket A
  exposure/         Look-through / risk motoru                           — Paket B
    tools/          Graf çizimi, HTML çıktısı, fixture dönüşümü (elle çalışır)
  scripts/          Komut satırı: corpus yükleme, araştırma, değerlendirme, review export/import
  tests/            pytest; fixtures/ ve recorded/ (kayıtlı LLM çıktıları)
  evaluations/      Gerçek LLM / piyasa verisi değerlendirmeleri (CI'da çalışmaz)
frontend/           Next.js (TypeScript, Tailwind, App Router)               — Paket C
deploy/             Test ortamı (compose.test.yml) ve smoke testi            — Paket C
docs/veri-sozlesmesi.md  Ortak veri sözleşmesi: alanlar, tablolar, yazma/okuma, API
docs/decisions/     Karar notları
docs/notes/         Veri bulguları, gold set rehberi, ölçüm kuralları, kullanım koşulları
docs/plans/         Sprint planları (güncel plan: issue #76)
docs/release-ve-rollback.md  Sürüm, deploy ve rollback adımları
docs/lisanslar.md   Kütüphaneler, araçlar ve verinin lisansları
docs/yapay-zeka-beyani.md    Yapay zekâ kullanımı beyanı
data/corpus.csv     Rapor listesi (KAP linki + SHA-256)
data/gold/          Elle etiketlenmiş değerlendirme verisi
data/review_decisions.json   Reviewer kararları (scripts.export_reviews / import_reviews)
data/raw/           KAP PDF'leri (<KOD>/<KOD>_<dönem>.pdf); başka yerde PDF yok
```

## Kurulum

Gereksinimler: Python 3.12, [uv](https://docs.astral.sh/uv/), Node.js 20+, Docker.

### Tüm sistem (Docker)

```bash
cp .env.example .env
docker compose up --build
```

- Web: http://localhost:3000 · API: http://localhost:8000/docs (başka bir şey bu portları kullanıyorsa
  `.env`'de `WEB_PORT` / `API_PORT`) · SeaweedFS admin: http://localhost:23646
  (kullanıcı/şifre: `.env`'deki `S3_ACCESS_KEY` / `S3_SECRET_KEY`) · S3 API: http://localhost:8333
- Durdurmak: `docker compose down` (verileri de silmek için `docker compose down -v`)
- Postgres ve SeaweedFS'i Docker'da çalıştırıp backend'i lokalde geliştirmek için:
  `docker compose up -d postgres seaweedfs`, sonra
  `cd backend && uv run alembic upgrade head && uv run uvicorn app.main:app --reload`
- PDF yükleme: `curl -F "file=@rapor.pdf" http://localhost:8000/documents` — ilk yüklemede `201`,
  aynı içerik tekrar gelirse `200` ve mevcut kayıt döner (kimlik: dosyanın SHA-256'sı).
- Okuma: `GET /documents` (sayfalı liste), `GET /documents/{id}`, `GET /documents/{id}/runs`
  (çıkarım çalışmaları), `GET /documents/{id}/holdings` (varsayılan: en son run; `run_id`,
  `only_ok`, `status` parametreleri, bkz. `docs/decisions/0008-extraction-run-secimi.md`).
  Tüm uç noktalar: http://localhost:8000/docs

### Ayrı ayrı geliştirme

```bash
# Backend
cd backend
uv sync
uv run pytest
uv run ruff check . && uv run ruff format --check .

# Frontend
cd frontend
npm install
npm run dev        # http://localhost:3000

# Git hook'ları (repo kökünde, bir kez)
uv tool install pre-commit
pre-commit install
```

Ortam değişkenleri: `cp .env.example .env`.

Backend testleri varsayılan olarak bellekteki SQLite üzerinde çalışır. Aynı testleri Postgres
üzerinde (CI'daki `backend-postgres` job'ı gibi) yerelde çalıştırmak için compose Postgres'inde
bir test veritabanı oluşturun ve `TEST_DATABASE_URL` ile `pytest` çalıştırın:

```bash
# Repo kökünde, bir kez
docker compose up -d postgres
docker compose exec -T postgres sh -c 'createdb -U "$POSTGRES_USER" fund_test'

# backend/ içinde (<şifre>: .env içindeki POSTGRES_PASSWORD)
TEST_DATABASE_URL="postgresql+psycopg://fund:<şifre>@127.0.0.1:5432/fund_test" uv run pytest
```

> **Uyarı:** Testler her testte tüm tabloları siler ve yeniden oluşturur. Bu yüzden veritabanı
> adı `_test` ile bitmelidir; başka bir ad verilirse (ör. `fund_platform`) test çalıştırması
> tablolara dokunmadan durur. `TEST_DATABASE_URL`'i asla geliştirme veritabanına yöneltmeyin.

### Frontend: mock ve gerçek veri

Frontend her özelliği (`documents`, `holdings`, `pdf`, `corrections`, `exposure`) ayrı ayrı mock
veriden ya da backend'den okuyabilir. Değişkenler yalnızca Next.js sunucusunda, istek anında
okunur; tarayıcı backend'i hiç çağırmaz. Aynı build her değerle çalışır.

| Değişken | Değerler | Varsayılan | Anlamı |
|---|---|---|---|
| `DATA_SOURCE` | `mock`, `api` | `mock` | `mock`: tüm özellikler mock veri kullanır. `api`: `MOCK_FEATURES` dışındaki tüm özellikler backend'i kullanır. |
| `MOCK_FEATURES` | virgülle ayrılmış özellik listesi | boş | Yalnızca `DATA_SOURCE=api` iken kullanılır. |
| `API_URL` | URL | `http://localhost:8000` | Backend adresi. |
| `MOCK_PDF_DIR` | klasör | `../data/raw` | Mock `pdf` özelliği için KAP PDF'lerinin klasörü (`<klasör>/<KOD>/<dosya adı>`). |

Mock veriler `frontend/src/lib/mock/data/` altındadır. Bilinmeyen bir değer sayfada değişkeni ve
değeri adıyla gösteren bir hata verir. Mock kullanan özellikler başlıkta `MOCK: ...` rozetiyle görünür.

```bash
# Hepsi mock (backend gerekmez)
cd frontend
cp .env.example .env.local     # DATA_SOURCE=mock
npm run dev

# Gerçek veri; gerekirse belirli bir özellik mock bırakılabilir
DATA_SOURCE=api MOCK_FEATURES= API_URL=http://localhost:8000 npm run dev
```

`docker compose` varsayılan olarak `DATA_SOURCE=api` ve boş `MOCK_FEATURES`
kullanır. Bir özelliği geçici olarak mock çalıştırmak için listeye ekleyin. Compose, mock `pdf` özelliği
için `./data/raw` klasörünü `web` konteynerine salt-okunur bağlar (`MOCK_PDF_DIR=/data/raw`).
Haftalık raporlar (`<KOD>/haftalik/`) bu yolla bulunmaz; demo için aylık raporları kullanın.

Gerçek exposure ekranı için önce doğrulanmış raporları veritabanına yükleyin. Komut standart
şablonları kaydeder, desteklenmeyenleri güvenle atlar ve tekrar çalıştırıldığında aynı baseline
run'ını çoğaltmaz:

```bash
docker compose up -d --build
cd backend
uv run python -m scripts.ingest_corpus
# Web: http://localhost:3000/funds/IRF
```

### Fon kodundan tam zincir (KAP)

```bash
cd backend
uv run python -m scripts.research_fund IRF --list               # KAP'taki raporlar, indirme yok
uv run python -m scripts.research_fund IRF                      # en yeni rapor ve alt fonları
uv run python -m scripts.research_fund IRF --as-of 2026-10-02   # bu tarihe en yakın rapor
```

`--as-of` yalnızca hangi raporun araştırılacağını seçer. Maruziyet ekranı fonun veritabanındaki **en yeni**
raporunu gösterir; daha yeni bir rapor yüklüyse `--as-of` sonucu ekranda görünmez (#67).

Raporu KAP'ta bulur, indirir, çıkarır, doğrular ve alt fonlara iner
([0015](docs/decisions/0015-kap-otomatik-kesif.md)). Elimizdeki PDF'ler yeniden indirilmez; yarıda kalan
çalışma aynı komutla sürer. Standart şablon dışındaki raporlar için `.env`'de `LLM_BASE_URL` ve
`LLM_MODEL` (gerekiyorsa `LLM_API_KEY`) dolu olmalı; yoksa `needs_llm` olarak bekler ve model gelince
aynı komut onları çıkarır. Her LLM çalıştırmasının süresi ve token sayısı `data/llm_runs.jsonl`'a yazılır.
Taranmış raporlar için `tesseract` (Türkçe) kurulu olmalı. KAP'ın kullanım koşullarını okuyun: [not](docs/notes/kap-tefas-kullanim-kosullari.md).

Exposure API: `GET /funds/{kod}/exposure?include_graph=true`. Recursive sonuç bağımsız matris
çözümüyle doğrulanır; cevap look-through öncesi/sonrası HHI'yi içerir. İkinci bir fonla ortak
etkin maruziyeti görmek için `compare_with={kod}` ekleyin.

Mevcut uç noktaların TypeScript tipleri backend'in OpenAPI dokümanından üretilir
(`frontend/src/lib/api/schema.d.ts`). Backend API'si değişince yeniden üretin:

```bash
cd backend
uv run python -c "import json; from app.main import app; print(json.dumps(app.openapi(), indent=2))" > ../frontend/src/lib/api/openapi.json
cd ../frontend
npm run gen:api
```

PDF, düzeltme ve exposure tiplerinin tamamı backend OpenAPI belgesinden üretilir.

## Çalışma kuralları

- `main`'e doğrudan push yok. Branch: `feat/...`, `fix/...`. Commit: `feat:`, `fix:`, `test:` önekli.
- Bir görev dört koşulla biter: kod yazıldı, testi var, bir arkadaş onayladı, CI yeşil.
- `backend/schemas/` değişiklikleri 3 onay ister.
- CI gerçek LLM API'sini asla çağırmaz; testler `backend/tests/recorded/` ile çalışır.
  Testlerde internet erişimi kapalıdır (yalnızca localhost). Gerçek LLM / piyasa verisi çağrıları
  `backend/evaluations/` altına yazılır ve elle tetiklenen *Evaluation* workflow'u ile çalışır.
- `.env` git'e girmez. KAP PDF'leri yalnızca `data/raw/` altında durur ve üzerine yazılmaz; yeni
  bir revizyon yeni dosya olarak eklenir (`docs/decisions/0007-pdfler-repoda.md`).
- PR'lar küçük (ideal < 300 satır **elle yazılmış kod**; üretilen dosyalar — `openapi.json`,
  `schema.d.ts`, mock JSON, kilit dosyaları — sayılmaz). Büyük bir iş birkaç commit'e bölünür ve
  açıklama sırayla okunacak şekilde yazılır. İnceleme 24 saat içinde.
- Önemli kararlar `docs/decisions/` altına yazılır.
- Veritabanı şeması yalnızca Alembic migration ile değişir; her migration geri alınabilir olmalı.
  Kurallar ve rollback prosedürü: [`.claude/skills/db-migrations/SKILL.md`](.claude/skills/db-migrations/SKILL.md)
  (Claude Code bu dosyayı migration işlerinde otomatik okur).
