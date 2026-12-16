# Veri bulguları ve dikkat edilecekler (Eylül 2026 IRF corpus'u)

Repo açılmadan önce (25 Ekim) yapılan veri incelemesinin kaydı; o günden beri **canlı liste** olarak
güncelleniyor. Kararlar ayrı notlar olarak `docs/decisions/` altında; burada bulgular, açık sorular,
elle look-through sonuçları ve §5'te çalışırken bulunan püf noktaları var. Projeyi şekillendiren yeni
bir bulgu çıktığında, düzeltmesiyle aynı PR'da §5'e kanıtı ve tarihiyle eklenir; eskiyen madde silinmez,
üstü çizilip neden eskidiği yazılır.

**İlgili veri dosyaları**
- `data/corpus.csv`: indirilen 58 rapor. İlk dört sütun repo şablonuyla aynı (`fund_code`,
  `report_period`, `kap_url`, `sha256`); ek sütunlar: `level` (IRF'ye göre seviye), `report_kind`
  (`monthly`/`weekly`), `period_start`/`period_end`, `primary` (`yes`: hesapta kullanılan rapor,
  `no`: diğer haftalar, `duplicate`: birebir kopya), `kap_upload_utc` (linkten çözülen yükleme
  zamanı), `pdf_created_utc`, `local_path`, `notes`.
- `data/irf_look_through_elle.csv`: IRF'nin elle çıkarılmış look-through ağacı (2. seviye 20 fon,
  3. seviye 28 pozisyon), yol ağırlıkları (`path_weight_in_root`) ve rapor durumuyla
  (`report_status`: `available`, `not_found`, `not_published`, `expected_unresolved`,
  `not_downloaded`). Ağırlıklar kesir; `weight_basis` şemadaki değerlerle aynı. Çıkarım ve look-through sonuçları
  bununla karşılaştırılacak (Paket B için de referans).
- PDF'ler: `data/raw/<KOD>/<KOD>_2026-09.pdf` (birincil), `haftalik/` (diğer haftalar),
  `haftalik/_kopya/` (birebir kopyalar). Repoda olup olmayacağı: [0007](../decisions/0007-pdfler-repoda.md).

## 1. Açık sorular

1. KAP'ta IRF'nin haftalık dışında ayrı bir **aylık** Eylül 2026 raporu var mı? ([0004](../decisions/0004-referans-tarih.md))
2. Look-through kesme eşiğinin değeri ([0002](../decisions/0002-look-through-kesme-esigi.md); öneri %0,05).
3. ~~Tek oran veren raporlarda (EIB, PGD, SUA ve Ziraat formatı) oran FPD'ye mi FTD'ye mi göre?~~ Kapandı (29.11): baktığımız dört raporda (EIB, SUA, ZBJ, GPZ) FPD; taban artık koddan çıkarılıyor, [0013](../decisions/0013-tek-oranli-raporlarda-agirlik-tabani.md).
4. FGS'nin haftalık raporu hangi haftaya ait? (PDF 01.10'da üretilmiş, başlıkta tarih yok.)
5. Hâlâ bekleyen ekip kararları: LLM erişimi (API mi, danışmanın GPU'su mu), 4. fon (GTM mi HIH mi).
   *(24.11: LLM kararı hâlâ açık; ara çözüm olarak model elle çalıştırılıyor, bkz. §5.6.)*
6. ~~PDF'ler repoda mı tutulacak?~~ Kapandı: evet, [0007](../decisions/0007-pdfler-repoda.md).

## 2. Veri bulguları

### 2.1 Kimlik ve dosyalar
- **Dosya adı güvenilmez.** GPB'nin raporu kaynakta bazen "GBP" adıyla iniyor.
- **Ad eşleştirme güvenilmez.** SUA raporunda fonun adı "QNB Finans Portföy Gümüş BYF" diye geçiyor. KAP'taki adı "QNB Portföy Gümüş Katılım BYF".
- **Borsa kodu ile KAP fon kodu farklı olabilir.** Borsa yatırım fonlarında (BYF) raporda borsa kodu (GMSTR) yazıyor, KAP fon kodu farklı (FGS). Bu fonlar için borsa kodu → fon kodu eşleme tablosu gerekecek.
- **Kurucu/yönetici alanı tutarsız.** EIB "Astra" adlı ama kurucu QInvest yazıyor; PGD'de kurucu "T. İş Bankası". Kimlik için bu alanlara güvenilmemeli.
- **Aynı içerik, farklı SHA-256.** AP7, PIS ve PKV'nin 07–11.09 raporları KAP'ta iki kez yayımlanmış: metin birebir aynı, PDF oluşturma tarihi aynı, hash farklı. `POST /documents`'ın SHA-256 tabanlı tekrar önlemesi bunları **iki ayrı belge** olarak kaydeder. Belge düzeyinde bu kabul edilebilir (iki ayrı dosya), ama çıkarım düzeyinde içerik bazlı bir kontrol gerekir (fon kodu + dönem + toplam değer); yoksa "reprocessing creates 0 duplicate holdings" kriteri bozulur.

### 2.2 Rapor türü ve tarih
- **Serbest ve kısa vadeli fonlar haftalık rapor yayımlıyor:** AP7, PIS, PKV, KVS, NLK, IRB. Bir ay içinde 4–5 rapor çıkıyor.
- **Haftalık raporların çoğunun başlığında hafta yazmıyor**, sadece "Eylül-2026". Hafta, PDF oluşturma tarihi ve pay fiyatlarının sırasıyla belirlendi. Örnek: 14.09'da üretilen rapor 07–11.09 haftası, 05.10'da üretilen 28.09–02.10.
- **IRF'nin kendi raporu da haftalık:** "Haftalık Pay Fiyatı", "Hafta içinde yapılan giderler" geçiyor. PDF 05.10'da üretilmiş.
- **IRB'de yanlış dosya "aylık" sanılmıştı:** aslında 07–11.09 haftalığıydı. Düzeltildi; birincil artık 28.09–02.10 haftalığı.
- **Birincil raporların tarihleri karışık:** bir kısmı aylık (30.09), bir kısmı haftalık (02.10; NLK 04.10). Fark en fazla 4 gün. Sonuçta her yolun rapor tarihi ve en büyük tarih farkı gösterilmeli.
- **KAP dosya linki yükleme zamanını içeriyor.** `.../api/file/download/<32 hex>` kimliğinin 17–28. karakterleri, milisaniye cinsinden yükleme zamanı (Hibernate UUID). Örnek: `4028328c a09bee8f 01a0a5505003 45e7` → 15.09.2026 13:44 UTC. Bu sayede başlığında tarih olmayan haftalık raporların haftası, dosyayı indirmeden belirlenebilir; `corpus.csv` içindeki `kap_upload_utc` sütunu buradan geliyor. Discovery aşamasında doğrudan kullanılabilir.
- **Aynı raporun yeniden yüklenmesi:** Pardus fonlarının (AP7, PIS, PKV) 22.09'da iki yüklemesi var (11:40 ve 13:37). 13:37 yüklemesi 14–18.09 raporu; 11:40 yüklemesi 07–11.09 raporunun tekrar yüklenmesi (bizdeki birebir aynı kopyalar). PIS üzerinden toplam değerle doğrulandı. Yani KAP aynı raporu farklı bir dosya kimliğiyle yeniden yayımlayabiliyor; discovery aynı raporu iki kez almamalı.
- **TMV:** Eylül raporu yayımlanmamış, son rapor Ağustos → unresolved.
- **ICN:** raporu bulunamadı → unresolved.
- **Ağustos sonu haftası karışabiliyor:** NLK'nin 31.08–06.09 raporu indirilen dosyalar arasındaydı; dönem filtresi şart.

### 2.3 Formatlar
Birincil 36 raporda 6 format ailesi var:

| Aile | Raporlar | Not |
|---|---|---|
| Standart şablon ("A-)Fonun Adı") | 24 rapor: IRF, BGP, DLY, ECA, ICH, IOO, IRB, TE4, GTF, PTO, TPF, AC4, AP7, BBF, KHA, PBI, PIS, PKV, KVS, IDY, SHE, TPC, TYH, FGS | Çoğu yönetici aynı şablonu kullanıyor. Kural tabanlı baseline için en iyi hedef. |
| Garanti | GTM, GPB, GPZ | Sayılar İngilizce formatta |
| Astra / Ünlü ("1- FONU TANITICI") | EIB, EID, PGD, SUA | Tek oran sütunu; fonlar "Katılma Belgeleri" bölümünde |
| Ziraat ("AYLIK RAPORU") | ZPO, ZBJ | Bölümler A–AA |
| Yapı Kredi | PPI | Kendine özgü; sayılar **İngilizce** formatta |
| Taranmış görüntü (Nurol) | NJR, NLK | Metin katmanı yok, OCR gerekli |

### 2.4 Çıkarım tuzakları (Paket A)
- **Sayı formatı rapora göre değişiyor.** Garanti ve Yapı Kredi İngilizce (`975,489,543.87`, `4,891,376,352.39`), diğerleri Türkçe (`378.395.976,36`). Ayrıştırıcı formatı rapordan almalı; tahmin `1,234` gibi değerlerde yanlış okur.
- **Yüzde yazımı farklı:** `0.07%`, `12,02`, `0,385880`, `%1,63`.
- **Borç işareti farklı:** IRF'de eksi; Garanti ve Ziraat'ta artı yazılıp etiketle (`(-)`) belirtiliyor. ReportSummary'de borç her zaman negatife normalize edilmeli.
- **ISIN iki satıra bölünebiliyor:** `TRMDLYWWWW` + `W9`. Birleştirip kontrol hanesiyle (check digit) doğrulanmalı. `W` dolgulu ISIN'ler de kontrol hanesi testinden geçiyor.
- **Uzun fon adları 3–6 satıra bölünüyor;** ISIN, adın ortasındaki bir satırda kalabiliyor. Standart şablonda değer satırı güvenilir çapa: ISIN, üstündeki en yakın değer satırına ait.
- **Garanti'de aynı hisse her alım lotu için ayrı satırda** (GTM'de AEFES 19 satır). Satırlar korunur, look-through öncesi ISIN bazında toplanır.
- **Bozuk karakter kodlaması:** GTM'de `ı` → `;` ("Sat;n"); ECA'da `İ` → `Ġ`, `ş` → `ġ`. Alıntı (quote) doğrulaması normalleştirmeden sonra yapılmalı.
- **Sayfa sırası bozuk olabilir:** TPF'de VIII–IX. bölümler I. bölümden önce geliyor.
- **OCR:** NJR'de çalışıyor ama ISIN'de O ile 0'ı karıştırıyor (`TRYNRPOO0789`, doğrusu `TRYNRPO00789`). **Kontrol hanesi bunu yakalamıyor:** iki ISIN de geçerli, çünkü harf (O=24) ve rakam (0) farklı uzunlukta rakam dizisine açılıyor ve Luhn bu değişimi bazen fark etmiyor. OCR'dan gelen ISIN bilinen ISIN'lerle karşılaştırılmalı (`isin.resolve_against_known`). Ortamda yalnızca İngilizce Tesseract var, Türkçe karakterler kayboluyor; `tur` dil paketi kurulmalı.
- **Negatif satırlar gerçek:** açığa satış (short) pozisyonları ve karşılık satırları negatif nominal,
  değer ve ağırlıkla basılıyor (IRB, AP7, TYH hisseleri; TPC'de ETF'ler; GTF, TPF tahvilleri). Sunumdaki
  "negatif ağırlık yok" doğrulaması (slayt 9) bu yüzden geçersiz; şema negatif değere izin veriyor.
- **Döviz satırları portföy değerine girmiyor:** IDY, ECA ve TPC'de `USD USD FED USD ... 0,00 0,00 2,89`
  gibi satırların FPD ağırlığı 0, FTD ağırlığı var; değerleri "hazır değerler" kalemindedir. Türev
  (VİOP) satırlarındaki değer de nominal tutardır. İkisi de portföy toplamı kontrolünden çıkarılır.
- **Bir satırda iki okuma mümkün:** VİOP nakit teminatında FTD sütunu boş, bu yüzden satırın son dört
  sayısı "değer, grup %, FPD %, FTD %" de olabilir "nominal, değer, grup %, FPD %" de. Doğru okuma,
  değer / portföy değeri = FPD % eşitliğinden seçilir.
- **Fon kodu her zaman tireyle yazılmıyor:** `BGP-AK PORTFÖY`, `IOO - İŞ PORTFÖY` yanında `KVS TL`,
  `IHK İŞ PORTFÖY`, `(CKL) YAPI KREDİ` biçimleri de var.
- **Raporlarda holding dışı bölümler var:** portföye alışlar/satışlar, İTFA'lar, giderler. SUA'da GMSTR yüzlerce kez alış satırında geçiyor, holding tablosunda ise bir kez. Çıkarım yalnızca "Fon Portföy Değeri Tablosu" bölümünden yapılmalı.
- **Boş bölüm başlıkları:** ZPO ve standart şablonda içi boş "YATIRIM FONU" başlıkları var. Başlık var diye fon var sanılmamalı.
- **ISIN örüntüleri:** fon payları `TRY…` / `TRM…`; hisseler `TRA…`, `TRE…`; devlet borçlanma `TRT…`; özel sektör `TRS…`, `TRF…`, `TRD…`; VİOP `TRV…`; yabancı ETF `US…`.

### 2.5 Ağırlık tabanı (Paket A ve B)
- Standart şablon her satır için iki oran veriyor: **FPD'ye göre** (fon portföy değeri) ve **FTD'ye göre** (fon toplam değeri). `weight_basis` alanı şart.
- IRF'de fark büyük: fonlar FPD'nin %93,20'si ama FTD'nin %81,98'i. FPD, FTD'nin %87,97'si; çünkü alacaklar (%14,95) ve borçlar (−%2,92) var.
- GTM'de FPD, FTD'nin %100,33'ü (sunumdaki örnek: %102,80). Ağırlıklar %100'e tamamlanmak zorunda değil.
- Garanti formatında "Grup%" ve "Toplam%" var; Astra, Ünlü ve Ziraat tek oran veriyor (taban belirsiz, Açık soru 3).

### 2.6 PDF'ten metin çıkarma karşılaştırması ([0006](../decisions/0006-pdf-metin-araci.md))
`backend/scripts/compare_pdf_text.py`, 6 format ailesinden birer raporda 5 aracı karşılaştırır. Ölçüt: elle seçilmiş değerler metinde var mı; bir satırın tüm alanları (kod, değer, oranlar) aynı satırda kalıyor mu.

| Araç | Doğru | Süre (6 rapor) | Token (IRF / GTM) | Not |
|---|---|---|---|---|
| pdfplumber | 13/17 | 2,3 sn | ~4.600 / ~14.600 | Satırlar bütün, en az token. Saf Python. |
| PyMuPDF (sort) | 13/17 | 0,3 sn | ~10.000 / ~38.700 | En hızlı; sayfa görüntüsü ve kelime koordinatı da verir (review ekranı için). |
| pdftotext -layout | 13/17 | 0,1 sn | ~10.100 / ~28.300 | İnsan okuması için en rahatı; sistem bağımlılığı (poppler). |
| pdfplumber layout | 13/17 | 2,4 sn | ~19.600 / ~17.700 | Boşluk dolgusu token'ı katlıyor. |
| MarkItDown | 12/17 | 8,7 sn | ~9.900 / ~15.200 | EIB'de bir satırı bozdu; en yavaş, ağır bağımlılıklar. |

- Doğrulukta araçlar arasında fark yok; farkı **token sayısı** yapıyor. LLM maliyeti token'la ölçeklendiği için pdfplumber, diğerlerinin yaklaşık yarısıyla aynı bilgiyi veriyor.
- Hiçbir araç bölünmüş ISIN'i birleştirmiyor (`TRMDLYWWWW` + `W9`) → `isin.join_parts`.
- Hiçbir araç GTM'deki bozuk font eşlemesini düzeltmiyor (`Satın` → `Sat;n`); sorun PDF'in içinde → metin normalleştirmesi gerekir.
- Taranmış raporlarda (NJR, NLK) hepsi boş döner → OCR ayrı adım.
- pdfplumber'ın tablo çıkarımı güvenilir değil: IRF'de 3 tablo buldu, GTM'de hiç bulamadı (çizgisiz tablolar). Metin tabanlı yaklaşım daha tutarlı.

### 2.7 Kural tabanlı baseline sonuçları
`backend/scripts/evaluate_baseline.py` (31.10.2026): standart şablondaki 23 birincil raporun hepsi
okundu (FGS dönemi belirsiz olduğu için atlandı), **1.474 satır**. 31.10'da 23/23 rapor doğrulamadan
geçiyordu; 22.11'de satır düzeyi kontroller eklenince **21/23**: BGP ve TPC'de birer satır, raporun
kendi basım hatası yüzünden `needs_review` (§5.4).
IRF'nin 20 alt fonu elle referansla birebir aynı (değer, ağırlık, ISIN, fon kodu); ICH, TE4 ve GTF'nin
alt fon listeleri de referansla aynı. Diğer 12 rapor (Garanti, Astra/Ünlü, Ziraat, Yapı Kredi,
taranmış) açıkça "desteklenmiyor" olarak reddediliyor. LLM çıkarımı bu çıtayı geçmeli (kriter 1).

## 3. IRF look-through sonuçları (elle)

**IRF (28.09–02.10):** toplam değer 378.395.976,36 TL. FPD 332.870.561,22. Alacaklar 56.572.172,96, borçlar −11.047.843,53. Fon dışı kalemler: NETGL hissesi, TEB mevduatı, VİOP nakit teminatı.

**2. seviye:** 20 alt fon, toplam 310.211.282,00 TL (FPD %93,20, FTD %81,98). Toplamlar raporla birebir tutuyor; 20 ISIN'in hepsi kontrol hanesinden geçiyor.
- En büyük 7 (FTD %): BGP 10,59 · IOO 10,46 · IRB 9,81 · ZBJ 8,56 · DLY 8,35 · PPI 8,17 · GPZ 8,11 → toplam ≈ %64.
- Rapor var: 18 fon. Unresolved: ICN (%0,04, bulunamadı), TMV (%0,07, yayımlanmamış).
- Fon tutmayanlar (2. seviyede biten): BGP, DLY, GPZ, IOO, IRB, PPI, ZBJ, PTO, TPF.
- ECA'nın yabancı ETF'leri (DRAM, DISK) yaprak olarak kalıyor; para birimi USD.

**3. seviye:** 28 fon pozisyonu, IRF içindeki toplam yol ağırlığı yaklaşık **%0,96**.
- ICH: 7 Pardus fonu (ICH'nin FTD'sinin %18,47'si).
- EIB: 8 fon; 6'sı girişim sermayesi (GSYF) veya gayrimenkul (GYF) fonu. Bunlar aylık portföy raporu yayımlamaz → beklenen unresolved.
- GPB: 4 Garanti fonu. TE4: 4 TEB fonu. NJR: 2 Nurol fonu. SUA (FGS), PGD (EID), GTF (KVS): birer fon.
- **Tekrar eden maruziyet:** EID hem EIB hem PGD içinde.
- **Döngü yok:** hiçbir alt fon IRF'yi tutmuyor.

**4. seviye:** PBI (ICH içinde) 30'dan fazla fon tutuyor; TPC (TE4 içinde) yerli ve yabancı BYF'ler tutuyor. Yol ağırlıkları: PBI ≈ %0,026, TPC ≈ %0,058. [0002](../decisions/0002-look-through-kesme-esigi.md) gereği burada durulur.

**Araştırma sorusu için ilk cevap:** yapı en az 4 seviye derin, ama ağırlığın neredeyse tamamı 2. seviyede. 3. seviye ≈ %0,96, 4. seviye < %0,1. Raporda yazmaya değer.

## 4. Plan ve süreç notları

İlk ay iş planı ve hafta 1 planının incelemesinden çıkanlar:

- **Paket dağılımı:** A (veri ve çıkarım) Mehmet Akif, B (exposure ve risk) Yusuf Eren, C (platform ve arayüz) Ahmet Emre. Ahmet Emre ile Yusuf Eren paketlerini takas etti.
- **Holding şeması en kritik bağımlılık;** üç onayla merge edilmeli. Taslak: `backend/schemas/holding.py` (PR `feat/schema-holding`). İçerdiği eklemeler:
  - `held_fund_code`: alt fon bağlantısı; graf bunsuz kurulamaz.
  - `value_tl`, `currency`: ECA'daki USD ETF'ler için.
  - Ayrı bir `ReportSummary`: portföy değeri, alacaklar, borçlar, toplam değer. Toplam toleransı kontrolü bunlarla yapılır.
  - Bu incelemeden gelen ekler: rapor türü (aylık/haftalık), kapsadığı tarih aralığı, `row_no` (lot satırları), `instrument_code` (borsa kodu; `held_fund_code`'dan ayrı), `weight_basis` için `unknown` değeri.
  - Şema yalnızca yapıyı zorlar; ISIN kontrol hanesi ve toplam toleransı gibi anlamsal kontroller kaydı reddetmez, `needs_review` yapar (kayıt kaybolmasın).
- **Snapshot sahipliği iki pakete dağılmış;** netleştirilmeli. Öneri: tablo ve tetikleyici C'de, snapshot üreten fonksiyon B'de.
- **"Geçerli kayıt" (effective holding) mantığı tanımsız:** orijinal kayıt + düzeltme. Kimin yazacağı belirlenmeli.
- **Exposure JSON formatı** Sprint 2 başı yerine Sprint 1 sonunda belirlenmeli; C erken başlayabilsin. *(24.11: hâlâ karar notu yok.)*
- **Gold set:** 12 rapor etiketlenmeli (~~en geç 5–6 Kasım~~ kaçtı; 24.11'de 4 taslak var: IRF, ICH, IRB, TPC). Held-out olacak 4 raporu Paket A sahibi etiketlememeli. `irf_look_through_elle.csv` ilk referans olarak kullanılabilir. Bkz. §5.6.
- **Bireysel katkı:** spec her öğrencinin kendi önemli işini yapmasını istiyor; başkasının paketinin kod işine girilmemeli.
- **CI gerçek LLM çağırmaz;** testler kayıtlı çıktılarla çalışır. Prompt injection test PDF'i (gömülü talimatlı rapor) gerekli.

## 5. Püf noktaları (canlı liste)

Çalışırken bulunan, projeyi şekillendiren noktalar. Her madde: ne, kanıt, ne yapıyoruz.

1. **Paketler arası sınırda test et (22–24.11).** #18 ve #19'daki üç hata da birim testlerin geçmediği
   sınırlardaydı: DB'den geri okunan değerler `NUMERIC(24,6)` ölçeğiyle gelir (`977400.000000`);
   `build_graph` tek grafta iki ağırlık tabanını reddeder; yükleme yarıda kalırsa önce yazılan satır
   boş bir nesneyi gösterir. Kural: PR öncesi DB'ye yaz-geri oku-yeniden doğrula, çıktıyı
   `build_graph`'a ver, G/Ç hatası enjekte et; yeni testin eski kodda gerçekten kırıldığını göster.
   Testler: `backend/tests/extraction/test_boundaries.py`.
2. **Sayıları metin olarak değil sayı olarak karşılaştır (24.11).** Ondalık hane sayısı kaynağa göre
   değişir (rapor `977.400,00`, DB `977400.000000`, API `977400`). `value_in_quote` artık sayı
   karşılaştırıyor.
3. **Bir rapor = bir ağırlık tabanı (24.11).** Eksik ağırlık satırın kendi tabanında türetilir
   (FPD → portföy değeri, FTD → toplam değer); `unknown`'da türetilmez. Saklanan kayıtlar FTD
   ([0009](../decisions/0009-agirlik-tabani-ftd.md)).
4. **KAP raporu kendi içinde tutarsız olabilir (22.11).** BGP Eylül: Ziraat mevduat satırında FPD 6,05
   basılı, ama değer/portföy değeri %5,71 ve grup toplamı da tutmuyor. TPC: "Yurtdışı Futures USD"
   teminatında 0,02, TL değere değil USD tutarına uyuyor. Sessizce düzeltilmez; satır `needs_review`
   olur. Satır düzeyi toleranslar tek ay / tek şablondan ölçüldü (değer toplamı %0,02, satır ağırlığı
   0,05 puan); diğer şablonlarda yeniden ölçülmeli.
5. **İsim, kimlik değil ama graf anahtarı olabiliyor (22.11).** ISIN'siz ve fon olmayan satırlarda
   `exposure.graph.node_key` adı kullanıyor. ~~Baseline para piyasası / döviz satırlarında satırın
   tamamını ad yapıyor (`TPP 01/10/26 0 38,90 500.532.876,71 ...`), bu yüzden her satır ayrı yaprak
   oluyor.~~ *(27.11: düzeltildi. Ad artık tutar, oran, tarih içermiyor: 201 satır temizlendi, korpusta
   sayılı ad kalmadı; PKV'de 71 yaprak 9'a indi, toplam ağırlık aynı. Banka ve döviz `instrument_code`
   olmaktan çıktı. Test: `test_money_market_rows_from_the_database_are_one_leaf`.)*
6. **Elle çalıştırılan model "kör" değil; gold set'e dokunmamalı (24.11).** LLM sağlayıcısı seçilene kadar
   çıkarım modeli bir Claude oturumunda elle çalıştırılıyor (`scripts/llm_manual.py`,
   `tests/recorded/`). O oturum baseline çıktısını ve IRF referansını görmüştü: bu kayıtlar boru hattını
   gösterir, doğruluk ölçmez. F1 / ağırlık hatası yalnızca bizim etiketlediğimiz gold set'ten ölçülür;
   gold set etiketleri aynı modelle üretilmez, held-out 4 raporu Paket A sahibi etiketlemez.
7. **Kayıtlı LLM çıktısı girdisine bağlı (24.11).** Kayıt; prompt, şema ve sayfa metninin sha256'sını ve
   PDF'in sha256'sını taşır. `pdf_text` ya da prompt değişirse kayıt "bayat" olur ve test kırılır; eski
   cevap sessizce geçmez.
8. **iCloud Masaüstü senkronu " 2" kopyaları üretiyor (24.11).** Repo `~/Desktop` altında olunca git dosya
   değiştirdiğinde iCloud `graph 2.py` gibi birebir kopyalar bırakıyor; pytest bunları da topluyor.
   Repo iCloud dışında tutulmalı; `git status`'ta `" 2."` görünürse silinmeli.
   *(30.11: yine 23 kopya çıktı, hepsi orijinalle aynı (bazıları yalnız satır sonu farkıyla); Çöp'e
   taşındı. Klasör iCloud'da "İndirilmiş tut" yapıldı.)*
9. **corpus.csv notları da eskiyor (24.11).** BGP satırında "Eylül raporu olamaz (muhtemelen Ağustos)"
   yazıyordu. Raporun ay sonu pay fiyatı 6,809489, IRF'nin 30.09'da BGP için kullandığı fiyatla aynı:
   rapor Eylül'e ait. Not düzeltildi.
10. **Gold taslakları baseline'dan doldurulmuş; doğrulanmadan ölçüm değil (24.11).** `data/gold/`'daki
    4 taslağın (IRF, ICH, IRB, TPC) 270 satırının 270'i baseline çıktısıyla birebir aynı (quote,
    değer, ağırlık, ISIN). Baseline'ı bunlara göre ölçmek F1 = 1,0 verir, bir şey kanıtlamaz; LLM'i
    ölçmek de "baseline'a benzerlik" ölçer. Her satır PDF'le tek tek kontrol edilip `TASLAK` notu
    kaldırılmadan bu dosyalardan doğruluk sayısı verilmez. `scripts/evaluate_extraction.py` taslak
    satır içeren dosyayı UNVERIFIED diye işaretliyor.
    *(29.11: kapandı. Akif 4 dosyanın 270 satırını `scripts/gold_review.py` sayfasında PDF şeridine
    bakarak tek tek kontrol etti, `TASLAK` kalmadı. Düzeltmeler hep ad / araç kodundaydı, puanlanan
    alanlarda değil: VİOP ve mevduat satırlarının kodları boşaltıldı, kirli VİOP adları sadeleştirildi,
    iki satıra bölünmüş adlar tamamlandı. TPC satır 7'de FGS korundu. Özet dosyaları mekanik
    kontrol edildi: her değer atıf yapılan sayfada basılı, bileşenler toplama kuruşu kuruşuna eşit.
    Baseline dördünde F1 = 1,000. Bunlar geliştirme raporları; çapa etkisine karşı her dosyada ikinci
    bir kişinin 5 rastgele satıra bakması gerekiyor, görülmemiş raporlarda ölçüm held-out set'le.)*
11. **ISIN'siz satırın kimliği değer değil (25.11, Yusuf'un #23 incelemesi).** Değerlendirme ISIN'siz
    satırları yalnızca değerle eşleştiriyordu; adı tamamen yanlış satır F1 = 1,0 alıyordu. Artık para
    birimi + `instrument_code` ya da ad (tam kelime olarak) da tutmalı. Genel kural: bir eşleştirme
    anahtarı yazarken "anahtarı tutan ama yanlış olan satır" testini de yaz. Gold rehberine kural 9
    eklendi (ISIN'siz satırda `name` = kurum / araç adı).
12. **Yerel kontrol koşmadıysa "geçti" deme (25.11).** Bu klonda pre-commit hook'u kurulu değildi ve
    `uv run pre-commit` venv'de yok; çıktısı atılan komut "geçti" sanıldı, #21 hygiene işinde kırıldı
    (`git diff` boş bağlam satırına tek boşluk yazar, trailing-whitespace siler). Kural: her kontrolün
    çıkış kodu açıkça okunur; repoda `uvx pre-commit run --all-files`; klonda `uvx pre-commit install`.
    Aynı turda: `setup-uv`'de `cache-dependency-glob`, `working-directory`'ye göre çözülür
    (`backend/uv.lock` → `backend/backend/uv.lock`, önbellek hiç yenilenmiyor). CI logundaki
    uyarılar da okunur.
13. **Döviz satırlarında `value` TL, ama sözleşme "`currency` cinsinden" diyor (27.11, açık).** KAP'ın
    değer sütunu her satırda TL: ECA `APP US EQUITY USD`: 500 adet × 299,89 USD × 48,93 =
    7.336.875,85 TL, saklanan `value` bu, `currency` ise `USD`. Korpustaki 43 TRY dışı satırın hepsi
    böyle. Ağırlıklar ve doğrulama toplamları TL'ye göre doğru; yanlış olan sözleşmedeki cümle
    (`docs/veri-sozlesmesi.md`, "Para birimi her satırda") ve `Holding.value` açıklaması. Değeri USD'ye
    çevirmek toplamları bozar ve kur her satırda basılı değil. Öneri: "`value` raporun değerleme para
    birimindedir (TL); `currency` aracın para birimidir". Şema ve sözleşme ortak, üç kişinin onayı
    gerekiyor. Aynı incelemede: `CAD` para birimi tablosunda yoktu, IDY'nin CAD nakdi `TRY` sayılıp
    `CASH:TRY` düğümüne karışıyordu; düzeltildi.
    *(29.11, Akif'in TPC kontrolü:)* TPC "Yurtdışı Futures USD Nakit Teminatı": nominal 835.998,44
    **USD**, değer 40.905.654,47 **TL**; oran tam 48,930300, raporun kendi Döviz satırındaki USD kuru.
    FPD toplamı yalnızca TL değerlerle tutuyor (835.998,44 ile 40 milyon eksik kalıyor). Kural:
    **nominal aracın para biriminde, değer TL** (nominal × raporun kuru). KAP'ın bu satırdaki 0,02'si
    de buradan: oranı USD nominalden hesaplamış (835.998,44 / FPD = %0,016). Bu satırda "USD" adın
    parçası (döviz cinsi sütunu boş); ad artık grup başlığından alınıyor.
14. **Rapor kendi portföy değerinin tamamını listelemeyebilir (29.11, ZBJ).** ZBJ'nin basılı satır
    oranlarının toplamı %97,822688; satır atlanmadı (sayfa görüntüsüyle kontrol edildi). Doğrulama
    `holdings_value_mismatch` verir, run `needs_review` kalır; eksik %2,18 uydurulmaz.
15. **Astra şablonu yüzde sütununa kesir basıyor (29–30.11, EIB, PGD, EID).** Ters repo / TPP satırı
    `%0,18` gibi satırların arasında `0,013053439` basar: yüzde okununca 100 kat küçük. Tek oran
    sütununun tabanı `infer_basis` ile sayılardan çıkarılır ([0013](../decisions/0013-tek-oranli-raporlarda-agirlik-tabani.md));
    uymayan satır işaretlenir, düzeltmeyle çözülür, tahmin edilmez.
16. **Raporun kendi ifadesi KAP künyesiyle çelişebilir; KAP kazanır (29.11, FGS).** PDF "Haftalık Pay
    Fiyatı" diyor, bu dosyayı taşıyan KAP bildirimi (1670727) "9. Aylık", "Eylül 2026 Aylık Rapor".
    Dönem KAP'tan alınır (#38).
17. **Döngüler gerçek (29–30.11).** ICH↔PBI, SUA↔SUB ve SUA→USY→SUB→SUA korpusta var. Look-through
    döngüyü ayrı raporlar; recursive ve matris yöntemi döngüyle birlikte 1e-9 içinde aynı sonucu verir.
18. **OCR metni belgenin metni olur (30.11, NJR, NLK).** Taranmış PDF'lerde metin katmanı yok. Tesseract
    (tur, 300 dpi) çıktısı PDF'in sha256'sıyla `data/raw/<KOD>/ocr/` altında saklanır; LLM isteği ve
    doğrulama bu metinle yapılır, kayıt `text_source` taşır. OCR hataları LLM okuma hatası gibi
    yakalanır: NJR'de `1,17` → `117` (satır dönüştürülemedi, toplam tutmadı), bir ISIN kontrol hanesi.
    Okunamayan bir satır (~60.000 TL, %0,005) atlandı ve kayıtta yazıyor. PDF değişirse eski OCR metni
    reddedilir (`OCRMismatch`).
19. **Aynı nakit iki yerde (30.11, NLK).** NLK EUR nakdini (1.000.303.199,77 TL) portföy tablosunda
    listeliyor ama tablonun kendi toplamına değil HAZIR DEĞERLER'e sayıyor: satırlar toplamı %20 aşar.
    Satır silinmez; doğrulama işaretler, insan karar verir.
    *(1.12, inceleme ekranından karar:)* satır sıfırlanmadı, rapor düzeyinde notla çözüldü. EUR nakit
    NLK'nin gerçek maruziyeti (FTD'nin %16,79'u); sıfırlamak onu look-through'dan düşürürdü. Satır
    hariç toplam FPD'den yalnızca %0,06 farklı, yani fazlalık tam bu çift sayım.
20. **PDF metni sütunları yapıştırabilir; bazı satırlar oran basmaz (30.11, GPB, GTM).** GPB'de
    `15,439,556.31100.00%`: değer alıntıda ayrı sayı değil (`value_not_in_quote`). GTM'de bir MPARK lotu
    hiç oran basmıyor: taban bilinmediği için türetilmez, satır raporlanır.
21. **Held-out'tan önce prompt dondurulur (30.11).** Karar 0010 prompt'a eklendi (`2026-11-30.1`), 7 kayıt
    aynı cevaplarla yeniden kaydedildi; held-out GPB, PGD, PPI bu sürümle, hiçbir gold etiketi yokken
    ve şablona özel kod yazılmadan cevaplandı. Etiketleri Yusuf ve Ahmet PDF'ten, çıkarım çıktısını
    görmeden yazar.
    *(1.12, Ahmet ve Yusuf'un #40 incelemesi:)* yeniden kayıt artık cevabın tarihini ve cevaplandığı
    prompt'u koruyor (`recorded_at`, `answered_prompt_version`; yeni olan `rerecorded_at`). 7 eski kaydın
    özgün tarihi git geçmişinden geri yazıldı; held-out kayıtlarda `answered_prompt_version` =
    `2026-11-30.1`, yani dondurulmuş prompt, dosyadan doğrulanabiliyor.
22. **OCR hatası ISIN kontrol hanesinden geçebilir (1.12, NJR).** OCR `T`'yi `1` okuyor:
    `TRD190728T16` → `TRD190728116` kontrol hanesinde yakalandı, ama `TRT131032T13` → `TRT131032113`
    tesadüfen geçerli bir kontrol hanesi veriyor ve doğrulamadan geçti. Kontrol hanesi OCR'ın harf/rakam
    karışıklığını her zaman yakalamaz (`test_check_digit_does_not_catch_ocr_o_zero_swap` O/0 için aynısını
    gösteriyor). OCR'lı raporlarda ISIN'ler PDF görüntüsüyle karşılaştırılır; düzeltme inceleme ekranından,
    notla yapılır.
    *(1.12, inceleme ekranından:)* NJR'nin iki ISIN'i sayfa görüntüsüyle karşılaştırılıp düzeltildi
    (satır 37 `TRT131032T13`, satır 39 `TRD190728T16`). Satır 37 işaretli değildi. Nasıl bulundu: NJR ve
    NLK'nin 69 ISIN'i aynı sayfaların 200 ve 400 dpi'lık iki ayrı okumasıyla karşılaştırıldı (300 dpi'lık
    yeniden okuma aynı hatayı tekrarlar, işe yaramaz); ayrışan 4 satır (NJR 31, 37, 39, 40) görüntüden
    okundu, 2'si yanlıştı. NLK'de ayrışma yok. Bir satırdaki düzeltme o satırı incelenmiş sayar; ayrıca
    not yazarak çözmek gerekmez.
23. **Dönemi KAP söylüyor, başlıktan çözmeye gerek yok (16.12).** Bildirim listesinde her raporun birimi
    (`AB` ay, `HB` hafta) ve numarası var. Haftalar ISO değil, yılın ilk pazartesisinden sayılıyor: 39. hafta
    28.09–02.10. AP7'nin elle çözülen haftalarının hepsiyle aynı.
    **Elle tarihlemede iki hata çıktı:**
    - IRF, TPC, ECA, IDY (ve benzeri) `corpus.csv`'de haftalık (28.09–02.10) yazıyor ama KAP'a "9. Aylık"
      bildirilmiş. İçerik de ay sonunu gösteriyor: ECA'daki tarihler 30.09'da bitiyor, hiç Ekim yok.
      "Haftalık Pay Fiyatı" ifadesi haftalık rapor demek değil. Kod KAP'ın dönemini kullanıyor;
      `corpus.csv`, gold dosyaları ve kayıtlar değiştirilmedi.
    - USY'nin dosyası yanlış hafta: 28.09–04.10 yazıyordu, ama "40. Hafta" KAP'ta 05–09.10 ve raporun
      içinde 12.10.2026 tarihi var. `corpus.csv` ve kayıttaki dönem düzeltildi. IRF'ye en yakın rapor
      KAP'taki 39. hafta; henüz indirilmedi (USY'nin IRF'deki payı %0,283).
24. **KAP düzeltmeyi işaretliyor; AP7 kopyasının sırrı (16.12).** `_kopya/` altındaki 07–11.09 kopyası bir
    yeniden yayım değildi: 22.09 14:43'te 37. hafta (14–18.09) bildirimine yanlışlıkla önceki haftanın PDF'i
    eklenmiş, 16:45'te doğrusuyla düzeltilmiş. KAP ilkini `DUZELTILEN`, ikincisini `DUZENLENEN` diye
    işaretliyor. PDF başlıkta hafta yazmadığı için hatayı PDF'ten görmek mümkün değildi.
25. **KAP fon kimlikleri büyük ya da küçük harfli olabilir (16.12).** Yalnız küçük harf kabul eden bir desen
    36 fonumuzdan 13'ünü kaçırıyordu. FGS ise listede hiç yok (borsa kodu GMSTR ile de).
26. **İnceleme kararları da veridir (16.12).** IRF'nin %99'u 18 inceleme kararına dayanıyor ve bunlar
    yalnızca bir dizüstündeki Postgres'teydi. `scripts/export_reviews.py` onları
    `data/review_decisions.json`'a yazar (#79); anahtar PDF sha256 + model + prompt sürümü + satır
    numarası. Temiz yüklemede kapsama kararsız %72,5, 16 kararla %96,7. Etiketlenmemiş held-out
    raporların 2 kararı dosyaya girmez; etiketler gelince komut yeniden çalıştırılır.
27. **Sayısı doğru, kendisi yanlış satır (16.12, #55).** ISIN, tür ve para birimi PDF ile
    karşılaştırılmıyordu: IRB'de bir ISIN'i Apple'ınkiyle değiştirmek işaretlenmiyordu. SUA ve USY'de
    gerçekten olmuştu: GMSTR'yi "HİSSE SENETLERİ" altında basıyorlar, iki kayıtta da `equity` idi ve
    FGS hiç açılmıyordu. Artık her satır kendi basılı satırlarına bağlanıyor (`extraction/identity.py`:
    alıntısından bir sonraki satıra kadar). Sayfaya bakmak yetmez: ISIN'i yer değiştirmiş iki satırın
    ikisi de aynı sayfadadır. Tür, bölüm başlığıyla karşılaştırılır. 38 raporun 2.539 satırında yanlış
    alarm yok; aynı kontrol PBI'de baseline'ın 7 fonun ISIN'ini kaçırdığını buldu (ilk yarısı satırın
    ortasında basılı), düzeltildi. **Sınır:** OCR bölüm başlıklarını kaybediyor (NJR altı başlıktan
    yalnız birini koruyor), orada tür kontrolü yapılmaz.
28. **Uzun raporlarda modele yalnız tablo gider (16.12, #56).** SUA'nın raporu 105 sayfa ve 448.000
    karakter; portföy ve toplam değer tabloları 82 satır, 4.000 karakter. Gerisi alış-satış listeleri:
    hem boşuna token, hem de holding sanılabilecek satırlar. Cevap da uzar: GTM'nin 417 satırı tek
    cevapta 180.000 karakter. Canlı modele tablo 80 satırlık parçalarla gider (`extraction/parts.py`);
    her parça hangi bölümün devamı olduğunu söyler, toplam değer tablosu bölünmeden ayrı sorulur, yarıda
    kesilen cevap fark edilip ikiye bölünerek yeniden sorulur. 15 kayıtlı raporda parçalar tek cevapla
    birebir aynı satırları veriyor (gösterileni okuyan sahte modelle; **gerçek modelle henüz denenmedi**).
29. **Toplamlar küçük bir kaybı görmez, kullanılmayan satır görür (16.12).** Değer toplamı toleransı
    %0,02; GTM'nin düşen MPARK lotu fonun %0,004'ü. Artık tabloda tutar basan her satırın bir holding'e
    ait olması gerekiyor (`row_not_extracted`). 38 raporda yalnız iki satır çıktı ve ikisi de gerçekten
    kayıp: GTM MPARK ve NJR AYTEMİZ. Toplam değer tablosunun başlığı yoksa (Yapı Kredi) tablonun nerede
    bittiği bilinmez ve kontrol yapılmaz.
