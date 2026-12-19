# Ölçüm kuralları (kriter 1)

Held-out raporlardaki doğruluk sayısının nasıl hesaplanacağı. Kurallar **puanlamadan önce** yazılır ve
dondurulur; sonucu görüp kural seçmek ölçümü geçersiz kılar. Komut bu dosyayı okur ve dondurulmamışsa
held-out'u puanlamaz (`backend/scripts/final_evaluation.py`).

- **Durum:** kurallar onaylandı (#57): Akif ve Yusuf (17.12), Ahmet (18.12). Henüz dondurulmadı.
- **Donduruldu:** — (tarih buraya yazılır: `YYYY-AA-GG`, onaylayanlar)

## 1. Ne zaman puanlanır
Hepsi sağlanmadan held-out puanlanmaz:
- bu dosya dondurulmuş;
- dört etiket dosyası da var, boş değil ve `TASLAK` satırı yok;
- ikinci bir kişi her dosyada 5 rastgele satıra bakmış (`scripts.gold_spot_check`; satırları dosyanın
  hash'i seçer, kayıt `data/gold/kontrol.csv`'de, dosya değişirse kontrol yenilenir);
- kodda commit edilmemiş değişiklik yok.

Prompt ve şablona özel kod, ilk puanlamadan sonra held-out sonucuna bakılarak **değiştirilmez**. Bir hata
düzeltilirse ilk sonuç da raporda kalır ve yenisinin yanına ne değiştiği yazılır.

## 2. Hangi raporlar
| Set | Raporlar | Ne söyler |
|---|---|---|
| Geliştirme | IRF, TPC, ICH, IRB | Kuralları bunlara bakarak yazdık; etiketler baseline çıktısından başladı. **Uyum, doğruluk değil.** |
| Held-out | GPB, PGD, PPI, DSP | Doğruluk sayısı yalnızca buradan verilir. |

Raporda açıkça yazılacak sınırlar:
- Dört rapor küçük bir örneklem; sayı bütün KAP raporları için bir garanti değildir.
- GPB ve PGD'nin çıkarım sonucuna Paket A sahibi 30.11'de inceleme ekranında baktı. Prompt bundan önce
  dondurulmuştu ve etiketleri Yusuf sonucu görmeden yazıyor.
- PBI artık held-out değil (bir tolerans onunla ölçüldü); yerine DSP seçildi
  ([gold-set-rehberi.md](gold-set-rehberi.md)).

## 3. Üç çıkarıcı, aynı raporlar
- **baseline:** kural tabanlı okuyucu, yalnızca standart şablon.
- **llm:** model, her rapor için tek deneme. Hangi model ve prompt sürümü olduğu sonuçta yazar.
  Kurallarla birlikte dondurulan prompt sürümü `2026-11-30.1/parts-1`: 30.11'de dondurulan metin, ama
  modele raporun tamamı değil yalnızca iki tablosu, parça parça gönderilir (#83).
- **pipeline:** sistemin gerçekte yaptığı: baseline okuyabiliyorsa o, okuyamıyorsa model.

## 4. Bir satır ne zaman doğru
1. Etiketteki bir satırla eşleşir: aynı ISIN ve aynı değer (kuruşu kuruşuna). ISIN'siz satırda ayrıca
   para birimi ve araç kodu ya da ad da tutmalı.
2. Tür ve fon kodu da doğrudur.
3. Alıntısı söylediği sayfada bulunur ve satırın değerini gösterir. Yoksa satır, sayıları doğru olsa
   da yanlış sayılır. (PDF metninin değeri sonraki sütuna yapıştırması alıntı hatası değildir.)

Modelin verdiği ama koda çevrilemeyen satır da yanlış bir satır sayılır; sessizce düşmez.

Aynı satır iki kez verilirse raporda önce gelen (satır numarası küçük olan) sayılır, diğeri yanlıştır.

Yanlış değer ya da ISIN iki kez cezalandırılır: uydurulmuş bir satır ve kaçırılmış bir satır.

**Raporda basılı olmayan fon kodu:** etiketleyen kodu KAP'tan bulur, prompt ise basılı olmayan kodu boş
bıraktırır. Etiketleyen nota `kod KAP'tan` yazdıysa (yalnız o zaman) boş kod kabul edilir ve ayrıca sayılır (`unlinked_funds`), çünkü o fon
look-through'da açılmaz. Yanlış kod her durumda yanlıştır.

## 5. Başarısızlıklar nasıl sayılır
| Durum | Sayım |
|---|---|
| `unsupported` (baseline şablonu okuyamıyor) | 0 satır bulundu; etiketteki bütün satırlar kaçırılmış |
| `failed` (model cevap vermedi ya da cevap kullanılamıyor) | aynı |
| `no_run` (model henüz çalıştırılmadı) | aynı; böyle bir tablo final sonuç olarak **kullanılmaz** |

Hiçbir rapor sessizce atlanmaz.

## 6. Verilen sayılar
- **F1:** her rapor için ayrı, ayrıca dört raporun satırları tek listede birleştirilerek (havuzlanmış).
  En düşük raporun F1'i de yazılır: büyük bir rapor küçüğün hatasını gizleyebilir.
- **Ağırlık hatası:** eşleşen satırlarda, basılı orana göre yüzde puan; en büyük ve ortalama. Tek oranlı
  raporda etiket `unknown`'dır, basılı sayılar karşılaştırılır. FPD ile FTD karşılaştırılmaz, ayrı sayılır
  (`basis_mismatches`); tek bir eşleşen satır bile karşılaştırılamadıysa ağırlık hedefi **ölçülemedi**
  sayılır, tuttu sayılmaz. Oranı basılı olmayan satır bu ölçüme girmez. Kaç satırın karşılaştırıldığı yazılır.
- **Alıntılar:** sayfasında bulunan alıntı sayısı.

**Hedef:** held-out'ta `pipeline` için havuzlanmış F1 ≥ 0,95 ve en büyük ağırlık hatası ≤ 0,10 puan.
Tutmazsa hedef değil, sonuç yazılır.

**"LLM baseline'ı geçiyor mu?"** Standart şablonda baseline zaten çok iyi, o yüzden dürüst soru kapsama:
aynı raporlarda kaçını okuyabildiler (`Read` sütunu) ve okuduklarında ne kadar doğrular.

## 7. Komut ve kayıt
```bash
cd backend && uv run python -m scripts.final_evaluation held-out --llm live
```

Held-out'ta her commit için, hangi model olursa olsun, **bir deneme** vardır: sonuç `data/evaluation/` altına commit'in adıyla yazılır, üzerine
yazılmaz ve yarıda kesilen deneme de dosya bırakır. Held-out başka bir komutla puanlanmaz. İçinde commit, prompt sürümü,
bu dosyanın, her etiketin, her PDF'in ve modelin ham cevabının sha256'sı vardır.
