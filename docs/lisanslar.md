# Kütüphaneler, araçlar ve veri: lisanslar (#73)

Ekim sunumunun 16. slaytı sürümlerin ve lisansların repoda listelendiğini söylüyor; bu dosya o
liste. Doğrudan bağımlılıklar, kurulu paketlerin kendi metadata'sından okundu (19.12.2026,
`backend/uv.lock` ve `frontend/package-lock.json` sürümleri). Dolaylı bağımlılıklar kilit
dosyalarındadır.

## Backend (Python 3.12) — imaja girenler

| Paket | Sürüm | Lisans |
|---|---|---|
| alembic | 1.20.1 | MIT |
| boto3 | 1.43.120 | Apache-2.0 |
| fastapi | 0.162.0 | MIT |
| networkx | 3.7 | BSD-3-Clause |
| numpy | 2.5.4 | BSD-3-Clause (bileşenleri 0BSD, MIT, Zlib) |
| pdfplumber | 0.11.10 | MIT |
| psycopg | 3.3.6 | LGPL-3.0-only (değiştirilmeden, kütüphane olarak kullanılıyor) |
| pydantic | 2.14.1 | MIT |
| pydantic-settings | 2.16.2 | MIT |
| python-multipart | 0.0.32 | Apache-2.0 |
| sqlalchemy | 2.1.6 | MIT |
| uvicorn | 0.54.0 | BSD-3-Clause |

## Backend — yalnız geliştirme ve değerlendirme (`dev` grubu, imaja girmez)

| Paket | Sürüm | Lisans |
|---|---|---|
| httpx2 | 2.16.0 | BSD-3-Clause |
| matplotlib | 3.11.2 | PSF tabanlı (Matplotlib License) |
| moto | 5.2.5 | Apache-2.0 |
| openpyxl | 3.1.5 | MIT |
| pymupdf | 2.0 | AGPL-3.0 ya da ticari (çift lisans) |
| pytest | 9.1.1 | MIT |
| pytest-socket | 0.8.1 | MIT |
| ruff | 0.17.2 | MIT |

**PyMuPDF AGPL'dir.** Yalnız PDF metin aracı karşılaştırmasında (`scripts/compare_pdf_text.py`,
karar 0006) kullanılıyor; üretim kodu pdfplumber kullanır ve `Dockerfile` `--no-dev` ile kurduğu
için imaja girmez. Üretim koduna eklenirse lisans yeniden değerlendirilmeli.

## Frontend (Node.js)

| Paket | Sürüm | Lisans | |
|---|---|---|---|
| next | 16.4.3 | MIT | çalışma |
| react, react-dom | 19.3.0 | MIT | çalışma |
| vis-network | 9.1.9 | Apache-2.0 ya da MIT | çalışma (graf görünümü; React Flow yerine) |
| tailwindcss, @tailwindcss/turbopack | 4.3.3 | MIT | build |
| typescript | 5.9.3 | Apache-2.0 | build |
| eslint, eslint-config-next | 9.39.5, 16.4.3 | MIT | geliştirme |
| openapi-typescript | 7.4.4 | MIT | geliştirme (API tipleri) |
| @types/node, @types/react, @types/react-dom | — | MIT | geliştirme |

## Servisler ve araçlar

| Araç | Lisans | Nerede |
|---|---|---|
| PostgreSQL | PostgreSQL License | compose `postgres` |
| SeaweedFS | Apache-2.0 | compose `seaweedfs` (S3 uyumlu depo, karar 0001) |
| uv | MIT ya da Apache-2.0 | backend imajının build aşaması |
| Tesseract OCR (+ `tur` verisi) | Apache-2.0 | taranmış raporlar; API imajına #90 ile girer |
| poppler-utils (`pdftoppm`) | GPL-2.0 ya da sonrası | OCR için sayfa görüntüsü; ayrı program olarak çağrılır, #90 ile |

## Veri

| Kaynak | Kullanım | Koşullar |
|---|---|---|
| KAP — Portföy Dağılım Raporları | çıkarımın kaynağı; PDF'ler `data/raw/` altında (karar 0007) | [`docs/notes/kap-tefas-kullanim-kosullari.md`](notes/kap-tefas-kullanim-kosullari.md) |
| TEFAS | yalnız elle bakıldı; `/api/` robots.txt ile kapalı | aynı not |
| TCMB EVDS | risk için haftalık getiri (#86, karar 0016) | kaynak gösterilerek kullanılabilir; ekranda kaynak yazar |

Bir bağımlılık eklendiğinde ya da sürüm yükseldiğinde bu tabloyu güncelleyin.
