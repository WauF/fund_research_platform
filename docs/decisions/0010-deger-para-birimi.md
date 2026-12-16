# 0010 — value alanı TL'dir; currency varlığın para birimidir

- **Tarih:** 2026-11-28
- **Durum:** önerildi (Paket B onayladı, #28 ve 16.12.2026; diğer onaylar bekleniyor)
- **Karar verenler:** Ahmet Emre Kurt

## Bağlam
Veri sözleşmesi (`docs/veri-sozlesmesi.md` §2 ve §3.2) `value` alanının `currency` cinsinden
olduğunu söylüyordu. Bu doğru değil: KAP raporlarının değer sütunu her zaman TL'dir.

- ECA, `APP US EQUITY` satırı: `currency = USD`, 500 adet, fiyat 299,890900 USD. USD cinsinden bu
  yaklaşık 149.945 USD eder. Saklanan `value` ise `7336875.85`, yani raporun bastığı TL tutar.
- ECA'nın portföy satırlarının değer toplamı (309.532.010,24) TL cinsinden fon portföy değerine
  (309.532.010,24) eşit. Bu, bütün değerlerin TL olduğunu gösteriyor.
- Baseline'ın okuduğu TRY dışındaki her satır aynı: standart şablondaki raporlarda 34 USD ve 5 EUR
  satırı. (#26 ayrıca 1 CAD satırı okuyor; `main` onu TRY olarak okuyor.)
- Sorunu Mehmet Akif Çavuş #26'da buldu ve yazdı.

Doğrulama toplamları ve ağırlıklar doğru, çünkü TL ile hesaplanıyor. Yanlış olan yalnızca
sözleşmenin metni ve `Holding.value` alanının açıklaması.

## Karar
- `Holding.value` ve `ReportSummary` tutarları raporun değerleme para birimindedir. KAP
  raporlarında bu her zaman TL'dir.
- `Holding.currency` varlığın kendi para birimidir; `value`'nun birimi değildir.
- Değerler varlığın para birimine çevrilmez.

## Değerlendirilen seçenekler
- A — değerleri varlığın para birimine çevirmek: toplamlar bozulur, kur her satırda basılı değil.
- B — ayrı bir `value_native` alanı eklemek: şema ve migration değişir; ihtiyaç olursa sonra
  yapılabilir.
- C — `value` TL kalır, metin düzeltilir: kod değişmez. **Seçildi.**

## Sonuçları
- Döviz riski `currency` alanından okunur.
- Tutarlar TL olarak toplanır.
- Yeni bir şablon TL dışında değer basarsa bu karar yeniden açılır.
