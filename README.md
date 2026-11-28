# Fund Research & Exposure Platform

CSE 496 bitirme projesi — Gebze Teknik Üniversitesi.
KAP'ta yayımlanan fon portföy raporlarını (PDF) yapılandırılmış `Holding` kayıtlarına çevirir ve
fon-içinde-fon yapılarında **look-through** ile gerçek varlık maruziyetini hesaplar.

**Ekip:** Mehmet Akif Çavuş · Ahmet Emre Kurt · Yusuf Eren Nalbant
**Danışman:** Fatih Özhamaratlı

## Repo yapısı

```
backend/            Python 3.12 (uv)
  app/              FastAPI uygulaması                    — Paket C
  storage/          SeaweedFS (S3) + DB repository katmanı — Paket C
  migrations/       Alembic veritabanı migration'ları      — Paket C
  schemas/          Ortak Pydantic şemaları (3 onay)       — Paket A
  extraction/       PDF → Holding çıkarımı (LLM)           — Paket A
  exposure/         Look-through / risk motoru             — Paket B
  tests/            pytest; fixtures/ ve recorded/ (kayıtlı LLM çıktıları)
  evaluations/      Gerçek LLM / piyasa verisi değerlendirmeleri (CI'da çalışmaz)
frontend/           Next.js (TypeScript, Tailwind, App Router)
docs/veri-sozlesmesi.md  Ortak veri sözleşmesi: alanlar, tablolar, yazma/okuma, API
docs/decisions/     Karar notları
docs/plans/         Sprint planları
data/corpus.csv     Rapor listesi (KAP linki + SHA-256)
data/raw/           KAP PDF'leri (<KOD>/<KOD>_<dönem>.pdf); başka yerde PDF yok
```

## Kurulum

Gereksinimler: Python 3.12, [uv](https://docs.astral.sh/uv/), Node.js 20+, Docker.

### Tüm sistem (Docker)

```bash
cp .env.example .env
docker compose up --build
```

- Web: http://localhost:3000 · API: http://localhost:8000/docs · SeaweedFS admin: http://localhost:23646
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

## Çalışma kuralları

- `main`'e doğrudan push yok. Branch: `feat/...`, `fix/...`. Commit: `feat:`, `fix:`, `test:` önekli.
- Bir görev dört koşulla biter: kod yazıldı, testi var, bir arkadaş onayladı, CI yeşil.
- `backend/schemas/` değişiklikleri 3 onay ister.
- CI gerçek LLM API'sini asla çağırmaz; testler `backend/tests/recorded/` ile çalışır.
  Testlerde internet erişimi kapalıdır (yalnızca localhost). Gerçek LLM / piyasa verisi çağrıları
  `backend/evaluations/` altına yazılır ve elle tetiklenen *Evaluation* workflow'u ile çalışır.
- `.env` git'e girmez. KAP PDF'leri yalnızca `data/raw/` altında durur ve üzerine yazılmaz; yeni
  bir revizyon yeni dosya olarak eklenir (`docs/decisions/0007-pdfler-repoda.md`).
- PR'lar küçük (ideal < 300 satır); inceleme 24 saat içinde.
- Önemli kararlar `docs/decisions/` altına yazılır.
- Veritabanı şeması yalnızca Alembic migration ile değişir; her migration geri alınabilir olmalı.
  Kurallar ve rollback prosedürü: [`.claude/skills/db-migrations/SKILL.md`](.claude/skills/db-migrations/SKILL.md)
  (Claude Code bu dosyayı migration işlerinde otomatik okur).
