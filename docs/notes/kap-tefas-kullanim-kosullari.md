# KAP ve TEFAS verisinin kullanımı (taslak)

- **Durum:** KAP koşulları 16.12.2026'da doğrulandı; açık işler aşağıda.
- **Sorumlu:** Mehmet Akif Çavuş (Paket A)
- **Tarih:** 2026-10-31

Sunumda "confirmed access and reuse terms for KAP and TEFAS" sözü verdik (Project Requirements).
Bu not, verinin projede nasıl kullanıldığını ve koşulların hangi noktalarının doğrulanması
gerektiğini toplar. Hukuki görüş değildir; şüpheli bir noktada danışmana sorulur.

## Projede kullanım
| Kaynak | Ne alıyoruz | Nasıl | Nerede duruyor |
|---|---|---|---|
| KAP | Fonların portföy dağılım raporları (PDF) | Eylül corpus'u elle ([0005](../decisions/0005-kap-elle-indirme.md)), sonrası koddan ([0015](../decisions/0015-kap-otomatik-kesif.md)) | Eylül: link + SHA-256 `data/corpus.csv`'de, PDF'ler `data/raw/`. Koddan çekilenler: PDF ve OCR metni nesne deposunda (SeaweedFS), kaynağı `document_sources` tablosunda; süre sınırı yok. Standart dışı raporun tam metni, tanımlıysa `LLM_BASE_URL`'deki modele gönderilir. PDF'ler yerelde (repoda olup olmayacağı [0007](../decisions/0007-pdfler-repoda.md)) |
| TEFAS | Günlük fon fiyatları (getiri serileri, Paket B) | Henüz başlanmadı | — |
| TCMB EVDS | Tahvil değerleri, BIST 100 getiri ve TLREF endeksleri, mevduat faizi, kur (getiri serileri) | Resmi web servisi, kişisel anahtarla günde en çok bir kez | Kaynak gösterilerek kullanılır ve yayımlanır; repoda ([0016](../decisions/0016-getiri-verisi.md)) |

- Amaç akademik (CSE 496 bitirme projesi), ticari değil.
- Veriler herkese açık yayımlanan bildirimler; kişisel veri içermiyor.
- Her çıkarılan değer kaynağına (rapor, sayfa, alıntı) bağlı; arayüzde kaynak gösterilir.
- Ham PDF'ler projenin dışına dağıtılmaz. Repo gizli kalmalı (0007'de B seçildi, bu şart).

## Doğrulananlar (16.12.2026, tarayıcıda)
- **KAP telif ve çekince bildirimi**
  (<https://kap.org.tr/tr/icerik/Diger/telif-hakki-ve-cekince-ihbari>): bilgiler yalnızca bilgi edinme
  amacıyla kullanılabilir. MKK'nın önceden yazılı izni olmadan kopyalamak, çoğaltmak, dağıtmak ve
  ileride kullanmak üzere saklamak yasak. Akademik kullanım için bir istisna yazmıyor.
- **kap.org.tr/robots.txt:** 404. 12.10.2026'daki tarama yasağı artık yayımlanmıyor.
- **tefas.gov.tr/robots.txt:** `/api/`, `/private/`, `/_next/` ve `/static/` herkese kapalı. Fiyat verisi
  `/api/` altından otomatik çekilemez (Paket B, getiri serileri).
- KAP dosya linklerindeki kimlik yükleme zamanını içeriyor
  ([0005](../decisions/0005-kap-elle-indirme.md)); bunu kullanmak ek istek gerektirmiyor.

## Açık işler
- [ ] **MKK'dan yazılı izin istenmeli** (kapdestek@mkk.com.tr): akademik kullanım, düşük hacim, kaynak
      gösterimi, PDF'lerin saklanması.
- [ ] **Repo herkese açık ve `data/raw/` altında KAP PDF'leri var.** Bu dağıtımdır.
      [0007](../decisions/0007-pdfler-repoda.md) "repo gizli kalır" ve "saklamayı yasaklayan bir madde
      çıkarsa bu karar yeniden açılır" diyor; ikisi de gerçekleşti. En az: repo gizliye alınır (Ahmet).
- [ ] tefas.gov.tr kullanım koşulları metni (Paket B ile).

## Sonuç
- **KAP:** teknik olarak erişilebilir, yazılı izin olmadan saklama ve dağıtım koşullara aykırı. İzin
  gelene kadar yalnızca gereken raporlar, düşük hacimde ve dağıtılmadan kullanılır.
- **TEFAS:** koşul metni doğrulanmadı; API yolu robots.txt ile kapalı.
