# Gold set etiketleme rehberi

Gold set, çıkarımın doğruluğunu ölçen elle etiketlenmiş rapor setidir (başarı kriteri 1:
held-out raporlarda F1 ≥ 0,95, ağırlık hatası ≤ 0,10 puan; taslak hedef, pilottan sonra
sabitlenir). Hedef: **12 rapor, en geç 5–6 Kasım.**

## Hangi raporlar
Her format ailesinden en az biri, zor durumları kapsayacak şekilde. **Held-out** raporları
prompt'u ve kuralları yazan kişi (Akif) görmez ve etiketlemez.

| Rapor | Aile | Neden | Set | Etiketleyen |
|---|---|---|---|---|
| IRF | standart | Kök fon; elle referans zaten var (`data/irf_look_through_elle.csv`) | geliştirme | Akif |
| ICH | standart | 7 alt fon, bölünmüş ad satırları | geliştirme | Akif |
| IRB | standart | Açığa satış (negatif) satırları, haftalık | geliştirme | Akif |
| TPC | standart | Yerli/yabancı BYF, döviz satırları (ağırlık 0) | geliştirme | Akif |
| GTM | Garanti | İngilizce sayılar, lot satırları, bozuk karakter | geliştirme | Akif |
| EIB | Astra | Tek oran sütunu, GSYF/GYF fonları | geliştirme | Akif |
| ZBJ | Ziraat | A–AA bölümleri | geliştirme | Akif |
| NJR | taranmış | OCR, O/0 karışıklığı | geliştirme | Akif |
| GPB | Garanti | Fon ve BYF satırları | **held-out** | Yusuf Eren |
| PGD | Astra | VİOP kısa pozisyon | **held-out** | Yusuf Eren |
| PPI | Yapı Kredi | İngilizce sayılar, kendine özgü düzen | **held-out** | Yusuf Eren |
| DSP | standart (beklenen) | Fon sepeti; PBI'nin yerine | **held-out** | Yusuf Eren |

Held-out dosyalarda ikinci kontrolü (5 rastgele satır) Ahmet Emre yapar.

**PBI neden çıktı, DSP nasıl seçildi (16.12).** PBI'de bir tolerans ölçülmüştü, yani görülmemiş
sayılmaz. Yerine gelen rapor yalnızca KAP'ın fon listesi ve bildirim listesiyle, PDF'i açılmadan
seçildi:
1. KAP'taki fonlardan adında "fon sepeti" geçen 155'i alındı (PBI de çok sayıda fon tutan bir fondu).
   Repoda adı geçen 6'sı (FSU, IRF, PBI, TEJ, TJI, TPC) çıkarıldı, 149 fon kaldı.
2. Kod sırasına dizilip `random.Random(64).shuffle` ile karıştırıldı (64: issue numarası).
3. Sıradaki ilk fon alındı: yöneticisinin bizdeki raporları standart şablonda olan ve KAP'ta düzeltilmemiş
   bir Eylül 2026 aylık raporu bulunan. İlk çıkan YTD (Yapı Kredi) idi; yönetici koşulu bundan sonra
   eklendi, çünkü PPI de Yapı Kredi ve held-out'ta standart şablondan hiç rapor kalmıyordu (kural
   tabanlı baseline yalnızca onu okur). MFS ve IZB'nin Eylül aylık raporu yoktu. Sonuç: **DSP**, Deniz Portföy
   Dengeli Fon Sepeti Fonu, [KAP 1672002](https://kap.org.tr/tr/Bildirim/1672002).

Şablonun gerçekten standart olduğu PDF açılınca belli olur; değilse rapor **değiştirilmez**, not düşülür.

## Dosya biçimi
`data/gold/<KOD>_2026-09.csv`, bir satır = raporun portföy tablosundaki bir satır.
Sütunlar `Holding` şemasıyla aynıdır (`backend/schemas/holding.py`):

```csv
row_no,page,quote,name,asset_type,isin,instrument_code,held_fund_code,currency,value,weight,weight_basis
1,1,"NETGL TL NET 60.000,00",NET GLOBAL ENDÜSTRİYEL YATIRIMLAR AŞ,equity,TRENETG00027,NETGL,,TRY,977400.00,0.0029,portfolio
```

Özet tablo ayrı dosyada: `data/gold/<KOD>_2026-09_summary.csv`
(`page,quote,portfolio_value,cash_equivalents,receivables,other_assets,liabilities,total_value`).

## Kurallar
Puanlama kuralları: [olcum-kurallari.md](olcum-kurallari.md).

1. **Sayılar kesir ve nokta ondalıklı:** `40.073.740,62` → `40073740.62`, `%12,02` → `0.1202`.
2. **Her basılı satır bir satırdır.** Garanti'de aynı hissenin her lotu ayrı satır; toplamayın.
   GRUP TOPLAMI satırlarını yazmayın.
3. **Ağırlık tabanı:** rapor FPD ve FTD veriyorsa FPD'yi yazın (`portfolio`). Tek oran varsa basılı
   oranı yazın, taban `unknown` kalır; hangi tabana göre olduğunu etiketleyen hesaplamaz. "Grup %"
   bu oran değildir. Satırda hiç oran basılı değilse `weight` boş kalır, nota yazılır; o satırın
   ağırlık hatası ölçülmez.
4. **İşaretler:** işaret raporda nasılsa öyle yazılır. Açığa satış ve karşılık satırları raporda
   negatifse (eksi ya da parantez) negatif; değilse eklemeyin. Özette borçlar her zaman negatif.
5. **ISIN** iki satıra bölünmüşse birleştirin (`TRMDLYWWWW` + `W9` → `TRMDLYWWWWW9`). Taranmış
   raporda O/0'ı PDF'e bakarak düzeltin. Raporda ISIN basılı değilse boş bırakın, başka yerden
   bulup yazmayın.
6. **held_fund_code** yalnızca yatırım fonu / BYF satırında; BYF'lerde borsa kodu ile KAP fon kodu
   farklı olabilir (GMSTR → FGS), KAP'ta kontrol edin. Yabancı ETF'lerde boş.
7. **Döviz satırları** ağırlığı 0 olsa da tabloda basılıysa yazılır (değer "hazır değerler"de).
8. **quote** satırın PDF'teki ilk basılı satırıdır; `page` o satırın sayfası.
9. **ISIN'siz satırlar** (mevduat, nakit, teminat, repo): `name` yalnızca kurum / araç adıdır,
   tutar veya oran içermez (`VIOP Nakit Teminatı`, `TEB A.Ş.`). Değerlendirme bu satırları değer,
   para birimi ve ad ile eşleştirir; ad, tahmindeki adın içinde tam kelimeler olarak geçmelidir.
   `instrument_code`'u yalnızca raporda gerçekten bir kod basılıysa yazın (banka adı kod değildir).
10. **Tür**, satırın raporda altında durduğu grup başlığına göredir (TPC'de hisse grubundaki altın
    sertifikası `equity`). **İstisna:** adında "Borsa Yatırım Fonu" ya da BYF geçen satır, hisse
    grubunda da basılsa `etf`'dir (SUA ve USY, GMSTR'yi hisse senetleri altında basıyor; `equity`
    yazılırsa alt fon bağı kopar). Açığa satışta ve başlık türü söylemiyorsa kâğıdın kendi türü yazılır.
11. **Fon kodu raporda basılı değilse** KAP'tan bulunur ve nota `kod KAP'tan` yazılır. Prompt basılı
    olmayan kodu boş bıraktırdığı için bu satırların nasıl sayılacağı #57'de kararlaştırılır.
12. **Vadeli işlemde değer,** oranlardan önceki tutardır (`86.943.780,00 0,00 0,00 0,00`), 0,00 değil.
    Geliştirme setinde 76 satır bu yüzden yanlıştı (#80).
13. Emin olmadığınız satırı atlamayın: yazın ve `notes` sütununa (isteğe bağlı) not düşün.

## Boş etiket sayfası (held-out)
Held-out raporlar sıfırdan, Excel dosyasına yazılır: `data/gold/sheets/<KOD>_2026-09.xlsx`. Dosyada
kuralların kısa hâli, dört bilgi alanı, satır tablosu ve özet tablo var. Sayılar **raporda basıldığı
gibi** yazılır (`12,02`, `977,400.00`); kesre çevirmeyi ve alıntıyı bulmayı program yapar.

**Bitirene kadar bu fonların sonucunu açmayın:** inceleme ekranı, `backend/tests/recorded/`,
[veri-bulgulari.md](veri-bulgulari.md) (§5'te GPB ve PGD'den örnek var).

1. PDF: `data/raw/<KOD>/<KOD>_2026-09.pdf`. DSP'ninki repoda yok: KAP sayfasından `DSP_2026.09.pdf`'i
   indirip `data/raw/DSP/DSP_2026-09.pdf` olarak kaydedin ("FTD" adlı ikinci ek değil).
2. Sayfayı doldurun, kaydedin, sonra:

```bash
cd backend && uv run python -m scripts.gold_sheet check DSP
```

3. **HATA** düzeltilmeden dosya üretilmez. **UYARI** "yeniden bakın" demektir: raporda gerçekten öyle
   basılıysa olduğu gibi bırakın ve not düşün; uyarı sussun diye değiştirmeyin.
4. Bitince `data/gold/` altındaki iki CSV'yi üretin, Excel dosyasıyla birlikte commit edin:

```bash
cd backend && uv run python -m scripts.gold_sheet convert DSP
```

Kontroller yalnızca Excel'e ve PDF'e bakar; çıkarım sonucuyla hiçbir karşılaştırma yapmaz. DSP
`data/corpus.csv`'ye ancak etiketler bittikten ve ölçüm kuralları (#57) dondurulduktan sonra eklenir.

## Kontrol
- Etiketleyen dosyayı bitirince satırların değer toplamını özet tablodaki portföy değeriyle
  karşılaştırır (doğrulamadaki kuralın aynısı: fark ≤ %0,5).
- Her dosyayı ikinci bir kişi rastgele 5 satırda PDF'le karşılaştırır (held-out dosyalarda
  Akif değil).

## Satır satır kontrol sayfası
Taslak dosyaları (`TASLAK` notlu satırlar) PDF'le karşılaştırmak için:

```bash
cd backend && uv run python -m scripts.gold_review TPC
```

`backend/evaluations/results/gold_review/TPC.html` oluşur (commit edilmez). Tarayıcıda açın:
- Her satırda PDF'te o satırın basıldığı şerit, yanında değerlendirmenin puanladığı alanlar.
  Sayılar raporun biçiminde (`977.400,00`, `%0,29`), göz göze karşılaştırılır.
- Sayfanın başındaki "Eksik satır kontrolü": her gold satırının etrafında numaralı kutu var.
  Kutusuz bir değer satırı gold'da eksik demektir.
- <kbd>D</kbd> doğru, <kbd>Y</kbd> yanlış (nota ne yanlış olduğunu yazın), <kbd>J</kbd>/<kbd>K</kbd>
  sonraki / önceki. Bitince "Kararları kaydet".

Sonra:

```bash
cd backend && uv run python -m scripts.gold_review TPC --apply ~/Downloads/TPC_review.json --by Akif
```

- **Doğru işaretlenen satırlarda:** `TASLAK` kalkar, nota kimin ve ne zaman doğruladığı yazılır.
- **Yanlış işaretlenenler:** yalnızca listelenir; düzeltmeyi CSV'de siz yaparsınız.
- **Sonradan değişen satır:** kontrolden sonra değişen satırın kararı geçmez. Sayfayı yeniden üretin ve
  yalnızca o satırlara tekrar bakın.

**Kontrolü başka bir yapay zekâya yaptırmayın (27.11).** TPC'yi Gemini'ye ekran görüntülerinden
kontrol ettirdik. Sayıları doğru okudu, ama iki "düzeltmesi" gold'a hata sokardı:
- GMSTR için `FGS` yerine `GMSTR` önerdi. Kural 6'ya aykırı: look-through'da alt fon bağı kopardı.
- Opsiyon satırlarına geçersiz kodları ISIN diye yazdırmak istedi: bir Bloomberg FIGI ve kontrol
  hanesi tutmayan bir kod.

Gold'daki her karar PDF'e bakan bir kişinindir.
