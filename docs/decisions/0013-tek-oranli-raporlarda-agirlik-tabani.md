# 0013 — Tek oranlı raporlarda ağırlık tabanı koddan çıkarılır

- **Tarih:** 2026-11-29
- **Durum:** önerildi (Paket C'nin onayı bekleniyor; Paket B onayladı, 16.12.2026)
- **Karar verenler:** Mehmet Akif Çavuş

## Bağlam
Standart şablon iki oran basar: FPD (portföy değerine göre) ve FTD (toplam değere göre). Diğer
şablonlar yalnızca bir "Oran (%)" sütunu basar ve hangi tabana göre olduğunu söylemez: Astra
(EIB), Ünlü (SUA), Ziraat (ZBJ) ve Garanti'nin "Toplam%" sütunu (GPZ).

LLM yalnızca kopyalar, hesap yapmaz (prompt kural 3). Bu yüzden bu raporlarda
`weight_basis: "unknown"` vermek zorundadır. Bu nota kadar `unknown` satırlar FTD'ye
çevrilemiyordu: run `needs_review` oluyor ve look-through'a hiç girmiyordu. Yani rule-based
baseline'ın okuyamadığı şablonlar, LLM ile okunsalar bile maruziyet ağacını açamıyordu.

`veri-bulgulari.md` §1, açık soru 3 de buydu: "Tek oran veren raporlarda oran FPD'ye mi FTD'ye
mi göre?"

## Karar
Taban, raporun basılı sayılarından **kodda** çıkarılır (`extraction/weights.py`,
`infer_basis`). Bu, LLM çıktısı çevrilirken ve doğrulamadan önce, rapor başına bir kez yapılır:
- Yalnızca tabanı `unknown` olan satırlar değerlendirilir ve değiştirilir. Raporun açıkça
  verdiği taban asla değiştirilmez.
- Türev ve ağırlığı 0 olan satırlar oy vermez, çünkü onların ağırlığı değer / taban değildir.
- Her taban (portföy değeri, toplam değer) için, `|değer / taban − ağırlık|` doğrulamanın satır
  toleransı (0,0005) içinde kalan satırlar sayılır. En çok satırın uyduğu taban kazanır; ancak
  oy veren satırların en az yarısı ona uymalıdır. Eşitlikte toplam hatası küçük olan seçilir.
- Hiçbir taban bu koşulu sağlamıyorsa satırlar `unknown` kalır ve look-through'a girmez (eski
  davranış).
- Seçilen tabana uymayan satırlar o tabanı yine alır ve doğrulama onları normal şekilde
  işaretler. Çıkarım bir hatayı gizlemez.

**Açık soru 3'ün cevabı:** baktığımız dört raporun hepsinde oran **FPD**'ye göredir.
- **ZBJ:** 6 ondalıklı basıyor; 159.023.529,53 / FPD = 0,350774, basılı değer tam bu. FTD ile
  0,351023 çıkardı.
- **GPZ, SUA, EIB:** büyük satırlarda fark görünüyor. GPZ: 501.506.078,63 → basılı 8,89; FPD ile
  8,893, FTD ile 8,904 çıkıyor.

## Değerlendirilen seçenekler
- **A — LLM'den tabanı tahmin etmesini istemek:** kural 3'e aykırı ("hesap yapma"). Model sayıya
  bakarak tahmin ederse bu doğrulanamaz bir karar olur.
- **B — `unknown` satırları hiç kullanmamak (eski davranış):** baseline dışındaki şablonların
  hiçbiri look-through'a giremez.
- **C — Tabanı kodda, basılı sayılardan, raporun tamamına bakarak çıkarmak (seçildi):**
  deterministik, tekrar üretilebilir ve testli (`tests/extraction/test_total_basis.py`).

## Sonuçları
- **Bu şablonlar look-through'a girebiliyor.** GPZ ve SUA'nın LLM çalıştırmaları doğrulamadan
  geçiyor.
- **Çıkarımın izi.** Satırlar kaydedildikten sonra taban raporda yazıyormuş gibi görünür; ayrı bir
  "çıkarıldı" alanı yok. İz şurada:
  - Run'ın `raw_output`'u modelin kendi cevabını saklar: o rapordaki satırlarda
    `"weight_basis": "unknown"` yazar. Kayıtlı taban ile `raw_output` birlikte okunursa, tabanın
    koddan çıkarıldığı görülür.
  - Kayıtlı LLM çalıştırmaları (`tests/recorded/`) aynı cevabı içerir ve CI'da tekrar oynatılır.

  Bunu satır düzeyinde göstermek (ör. bir `weight_basis_inferred` alanı) şema değişikliği olur.
  Gerekirse ayrı bir karar konusu.
- **Sözleşme §3.4 güncellenecek** (Paket C): `unknown` artık "her zaman look-through dışı"
  değil, "çıkarılamazsa look-through dışı" demek.
- **Yeni bir şablon iki oranı aynı sütunda karışık basarsa** (EIB'de olduğu gibi), çıkarım
  çoğunluğa göre karar verir; uymayan satırlar doğrulamada işaretlenir.
