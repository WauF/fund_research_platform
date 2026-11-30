# 0014 — Exposure API biçimi ve rapor seçimi

- **Tarih:** 2026-11-30
- **Durum:** kabul edildi
- **Karar verenler:** Yusuf Eren Nalbant, Ahmet

## Bağlam

Look-through motoru bir `Holding` listesiyle çalışıyor; veritabanında ise aynı fonun birden fazla
dönemi ve aynı dokümanın birden fazla extraction run'ı bulunabilir. İki run birlikte okunursa
ağırlıklar ikiye katlanır. Frontend ayrıca graf, açıklama yolları ve kalite bilgisini tek bir HTTP
cevabında bekliyor.

## Karar

- Kök fon için inceleme sonrası etkin durumu `ok` olan en yeni run'ın raporu kullanılır (#41).
  Düzeltmeler `storage.corrections.effective_run(run).holdings` üzerinden sayılara uygulanır;
  ham extraction satırları değiştirilmez.
- Kökün `period_end` değeri referans tarihtir. Her açılan alt fon için bu tarihe mutlak gün farkı
  en küçük olan etkin `ok` rapor seçilir; eşitlikte daha yeni dönem ve daha yeni run kazanır.
- Raporu olmayan alt fon grafta `unresolved` kalır; sessizce düşürülmez.
- `GET /funds/{fund_code}/exposure` recursive sonucu, katkı yollarını, girdileri, unresolved/cutoff
  dağılımını, grafı ve veri kalitesi alanlarını döndürür.
- Recursive sonuç `10^-9` toleransla bağımsız matris yöntemiyle kontrol edilir. Cevap doğrudan ve
  look-through HHI değerlerini içerir. `compare_with` verilirse iki fonun normalize edilmiş etkin
  maruziyetleri için `sum(min(w1, w2))` overlap sonucu da döner.
- `CASH:<currency>` birden fazla banka veya nakit satırını birleştirdiği için etiketi tek bir satır
  adı değil, `Nakit ve mevduat (<currency>)` olur.
- Bir raporun FTD ağırlıkları 1'e tamamlanmıyorsa net fark, o fona özel `Fon düzeyi diğer varlık
  ve yükümlülükler` yaprağında açıkça gösterilir; holding satırlarında görünmeyen pay kaybolmaz.
- `compare_with` fonunun incelenmiş başarılı raporu yoksa ana fon sonucu yine `200` döner;
  `overlap=null` ve açıklayıcı bir uyarı kullanılır.

## Sonuçları

- API yalnız doğrulanmış FTD (`weight_basis=total`) verisini üretim sonucu olarak sunar.
- Hangi doküman ve run'ın kullanıldığı `inputs` alanında açıklanır; sonuç yeniden üretilebilir.
- Rapor tarihleri farklı olabilir; fark `max_date_gap_days` ile bilgi olarak döner, tek başına hata
  veya uyarı sayılmaz.
- Frontend tipleri backend OpenAPI belgesinden üretilir; provisional exposure sözleşmesi kaldırılır.
