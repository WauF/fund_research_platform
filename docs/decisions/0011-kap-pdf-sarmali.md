# 0011 — KAP'ın Java sarmalındaki PDF'ler

- **Tarih:** 2026-11-29
- **Durum:** önerildi (Paket A ve C'nin onayı bekleniyor; Paket B de onayladı, #29)
- **Karar verenler:** Ahmet Emre Kurt

## Bağlam
KAP'tan indirilen rapor dosyaları düz PDF değil. Dosya, Java'da serileştirilmiş bir `byte[]` olarak
geliyor:

| Bayt | İçerik |
| :--- | :--- |
| 0–22 | Sabit sınıf başlığı `aced0005 7572 0002 5b42 acf317f8060854e0 02 0000 78 70` |
| 23–26 | PDF'in uzunluğu (big-endian, 4 bayt) |
| 27– | PDF'in kendisi (`%PDF-` … `%%EOF`) |

`data/raw/` altındaki 59 dosyanın 58'i bu sarmalla başlıyor ve hepsinde başlık birebir aynı.
Uzunluk alanı da her dosyada `dosya boyutu − 27` değerine eşit. Tarayıcılar, macOS Önizleme ve
`pdfplumber` (0006) bu dosyaları sorunsuz açıyor, çünkü PDF okuyucular `%PDF-` imzasını dosyanın
ilk ~1 KB'ında arıyor. `POST /documents` ise imzayı ilk baytta istediği için bu dosyaları
`415 File is not a PDF` ile reddediyordu. Sonuç olarak KAP'tan indirilen hiçbir rapor
arayüzden yüklenemiyordu.

## Karar
**A.** Yükleme, sarmalı sıkı biçimde tanıyıp dosyayı **olduğu gibi** kabul ediyor. Kabul için üç
koşul var: dosya sabit başlıkla başlamalı, 27. bayttan sonra `%PDF-` gelmeli ve uzunluk alanı
kalan bayt sayısıyla tutmalı. SHA-256, `size_bytes` ve S3'e yazılan içerik, yüklenen dosyanın
kendisinden hesaplanıyor. Düz PDF'ler önceki gibi çalışıyor.

## Değerlendirilen seçenekler
- **A — Sarmalı tanı, dosyayı değiştirmeden sakla.**
  - Artı: Doküman kimliği `data/corpus.csv`'deki SHA-256 ile aynı kalıyor. Sakladığımız dosya
    KAP'ın yayımladığı dosyanın birebir kopyası, 0007'deki "dosyanın üzerine yazılmaz" ilkesiyle
    uyumlu. Çıkarım tarafında değişiklik gerekmiyor.
  - Eksi: S3'teki nesne katı bir PDF değil. İleride `GET /documents/{id}/pdf` bu nesneyi
    `application/pdf` olarak sunduğunda okuyucuların hoşgörüsüne güveniyor (tarayıcılarda
    sorun yok).
- **B — Sarmalı soy, yalnızca PDF'i sakla ve hash'le.**
  - Artı: Saklanan nesne katı bir PDF. Aynı rapor sarmallı ya da sarmalsız gelse bile tek kayıt
    oluşuyor.
  - Eksi: SHA-256 değerleri `corpus.csv` ile uyuşmuyor (örnek: `AC4_2026-09.pdf` için ham dosya
    `36564261…`, soyulmuş PDF `7e6507ad…`). Corpus ile veritabanını eşleştirmek için ya
    `corpus.csv` güncellenmeli ya da ikinci bir hash tutulmalı. Saklanan dosya artık KAP'ın
    yayımladığı dosya değil.
- **C — `%PDF-` imzasını ilk 1024 baytta ara (okuyucuların kuralı).**
  - Artı: En basiti.
  - Eksi: Başına herhangi bir şey eklenmiş her dosyayı kabul ediyor. Yarım kalmış bir indirmeyi
    de ayırt edemiyor, oysa sarmaldaki uzunluk alanı bunu yakalıyor.

## Sonuçları
- KAP'tan indirilen raporlar doğrudan yüklenebiliyor. Yarım kalmış bir indirme `415` alıyor.
- KAP sarmal biçimini değiştirirse yeni biçim `415` alır. O durumda `KAP_WRAPPER_HEADER`
  güncellenmeli (`backend/app/documents.py`). `test_kap_wrapper_header_matches_the_corpus` testi
  sabiti corpus'taki gerçek bir dosyayla karşılaştırıyor.
- PDF'i sunacak bir uç nokta yazılırsa, istemciler katı bir PDF bekliyorsa sarmal sunum
  sırasında soyulabilir (ilk 27 bayt atlanır). Saklanan dosya değişmez.
- `GET /documents/{id}/pdf` (C6) sarmalı sunarken soyuyor: istemci her zaman `%PDF-` ile
  başlayan katı bir PDF alıyor. S3'teki nesne ve SHA-256 değişmiyor.
