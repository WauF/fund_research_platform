# 0014 — Exposure API biçimi ve rapor seçimi

- **Tarih:** 2026-11-30
- **Durum:** kabul edildi
- **Karar verenler:** Yusuf Eren Nalbant, Ahmet Emre Kurt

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
- Bir raporun FTD ağırlıkları 1'e tamamlanmıyorsa kalan pay kaybolmaz; rapor özetinden iki ayrı,
  fona özel yaprakla gösterilir (#49):
  - `(FTD − FPD) / FTD` → `Fon düzeyi diğer varlık ve yükümlülükler (<fon>)`: hazır değerler,
    alacaklar, diğer varlıklar ve borçlar. Holding değildir ama fon değerinin parçasıdır.
  - `FPD/FTD − Σw` → `Tabloda açıklanmayan fark (<fon>)`: tablonun FPD'yi açıklamayan kısmı
    (eksik veya yanlış okunmuş satır, hem tabloda hem hazır değerlerde sayılan kalem). Yalnız
    mutlak değeri %0,05'in üstündeyse eklenir; altı satır yuvarlamasıdır. Bu satır bir bilanço
    kalemi gibi etiketlenmez, çünkü hesaplamanın eksik kalan kısmını görünür tutar.
- Bu artık yapraklar enstrüman değildir: doğrudan ve look-through HHI yalnız enstrüman yaprakları
  üzerinden hesaplanır. Aksi halde HHI enstrüman yoğunlaşmasını değil muhasebe kalemlerini de
  ölçerdi. HHI ağırlıkları önce normalize ettiği için etki fona göre değişir: IRF'de artık satırlar
  dahil edilseydi look-through HHI 0,1007 yerine 0,0909 çıkardı (~%10 düşük; Akif'in #49 ölçümü).
- `compare_with` fonunun incelenmiş başarılı raporu yoksa ana fon sonucu yine `200` döner;
  `overlap=null` ve açıklayıcı bir uyarı kullanılır. Fon kodunun hiç kaydı yoksa uyarı bunu
  ayrıca söyler ("fon kodunu kontrol edin").

## Sonuçları

- API yalnız doğrulanmış FTD (`weight_basis=total`) verisini üretim sonucu olarak sunar.
- Hangi doküman ve run'ın kullanıldığı `inputs` alanında açıklanır; sonuç yeniden üretilebilir.
- Artık yapraklar açılmış yaprak sayıldığı için kapsama oranı biraz yükselir: tamamen yüklenmiş ve
  incelenmiş veritabanında IRF %99,00'dan %99,12'ye çıkar (Akif'in #49 ölçümü). Demoda anılan
  sayı budur.
- Rapor tarihleri farklı olabilir; fark `max_date_gap_days` ile bilgi olarak döner, tek başına hata
  veya uyarı sayılmaz.
- Frontend tipleri backend OpenAPI belgesinden üretilir; provisional exposure sözleşmesi kaldırılır.
