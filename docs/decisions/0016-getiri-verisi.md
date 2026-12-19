# 0016 — Risk için getiri verisi TCMB EVDS'ten

- **Tarih:** 2026-12-19
- **Durum:** önerildi (Paket B ve C'nin onayı bekleniyor)
- **Karar verenler:** Mehmet Akif Çavuş

## Bağlam
Kovaryans ve risk katkısı (#62) her look-through yaprağı için haftalık TL getirisi istiyor; bu veri
hiç yoktu (#60). Repo herkese açık, testler internete çıkmıyor ve 1–2 haftamız var.

## Karar
Tek kaynak **TCMB EVDS**. Kullanım şartları (madde 3) EVDS'te sunulan verinin **kaynak gösterilerek
kullanılmasına ve yayımlanmasına** izin veriyor, kullanıcıya ek ücret yansıtılmamak şartıyla. Borsa
İstanbul'un endeksleri (BIST 100, TLREF) de EVDS'te sunuluyor. Atıf `backend/returns/data/evds.json`
içinde; getiri gösteren ekran ve rapor da kaynağı yazmalı.

| Yaprak | Seri | Etiket |
|---|---|---|
| Hazine tahvili, 104 haftanın hepsi var | kendi gösterge değeri, kuponu eklenmiş | `observed` |
| Daha genç Hazine tahvili | kendi haftaları; öncesi, aynı türden en yakın vadeli tahvil (en çok 2 yıl fark) | `proxy` |
| Borsa İstanbul payı | BIST 100 **getiri** endeksi (temettü dahil) | `proxy` |
| Repo, para piyasası | BIST TLREF endeksi | `proxy` |
| TL mevduat ve nakit | 1 aya kadar vadeli TL mevduat faizi (TCMB bileşik yıllık oran yayımlıyor) | `proxy` |
| USD, EUR mevduat ve nakit | TCMB kuru, faizsiz | `proxy` |
| Özel sektör tahvili, bonosu, kira sertifikası | BIST TLREF endeksi | `proxy` |
| Yabancı kıymet, BYF, türev, açılamayan fon, fon düzeyi kalemler, TÜFE'ye endeksli ve özel ihraç Hazine kâğıtları | — | `none` |

- **Hafta:** cumadan cumaya basit TL getirisi, herkes için aynı tarihler, referans tarihten önceki son
  cumada biten 104 hafta. Tatil cumasında ondan önceki son değer; 4 günden eskiyse o hafta
  boş kalır, sıfır yazılmaz.
- **Kupon kayıp değildir.** EVDS değeri birikmiş faizi içerir ve kupon günü kupon kadar düşer
  (TRT070329T15, 09.12.2026: 108,46 → 99,64). Ödenen kupon bir önceki gün yayımlanan orandır; kupon
  günleri vadeden geriye 91 ya da 182 günde birdir. Değişken faizlide önceki günün oranı
  yoksa ya da düşüş takvimle uyuşmazsa seri kullanılmaz, kupon tahmin edilmez.
- **Repo teminatının fiyatını almaz:** satırdaki ISIN teminatındır, getiri gecelik faizdir.
  **#85 gerekir:** bugünkü graf aynı ISIN'li repo ile tahvili tek yaprakta birleştiriyor.
- **Veri repoda:** `scripts.fetch_returns` bir kez indirir, kaynak, tarih ve SHA-256 ile
  `backend/returns/data/`'ya yazar. Vadesi yeni dolmuş ya da dolmamış **bütün** Hazine tahvilleri
  iner; yeni bir fon için yeniden indirmek gerekmez. Testler ve API yalnız bu dosyayı okur.
- **Anahtar kişiseldir** (`MARKET_DATA_API_KEY`), yalnız indiren kişinin `.env` dosyasındadır. EVDS
  günde bir kez çekilmesini istiyor; komut aynı gün ikinci kez indirmez (`--again` ile zorlanabilir).

## Değerlendirilen seçenekler
- **Borsa İstanbul DataStore** (pay kapanışları): gerçek pay getirisi. Ama şartları dosyaların üçüncü
  kişilerle paylaşılmasını ve robotla indirmeyi yasaklıyor: repoya, ortak veritabanına, hatta takımın
  diğer üyelerine giremez; fiyatlar da düzeltilmemiş. Paylar IRF'nin %11'i; ileride eklenebilir.
- **Yahoo, İş Yatırım, Stooq:** otomatik erişim `robots.txt` ya da kullanım şartlarıyla kapalı.
- **TEFAS fon fiyatları:** `/api/` robots.txt ile kapalı; yaprakların değil fonların getirisi.

## Sonuçları
- Kapsam (IRF, 30.09.2026, 19.12.2026'da inen veriyle): `observed` %4,8, `proxy` %82,0,
  `none` %13,2. `none`'ın neredeyse hepsi bankadaki para ve alacak gibi fon düzeyi kalemler (%12,5).
- **Payların tek tek riski görünmez.** Hepsi aynı endeks olduğu için aralarındaki korelasyon 1 çıkar;
  bu bir ölçüm değil, vekilin sonucudur. Ekran korelasyonu pay pay göstermemeli, payları tek kalem
  göstermeli ya da vekil olduklarını yazmalı (#62, #70).
- **Toplam risk büyük olasılıkla düşük tahmin edilir:** özel sektör kâğıdında kredi ve uzun vadeli
  faiz riski, payda şirkete özgü risk yok.
- **Değişken faizli tahvillerin günlük değeri gürültülü:** kupon oranı ödemeden bir gün önce
  kesinleşiyor, değer de seyrek işlemleri izleyip birkaç günde geri dönebiliyor (TRT031029T10,
  11.04.2026 cumartesi: +%4,8). Haftalıkta çoğu sönüyor (ardışık haftalar arası korelasyon −0,05), ama
  bu tahvillerin oynaklığı (haftalık medyan %0,71) bir miktar yüksek çıkar. Veriyi düzeltmiyoruz.
- TÜFE'ye endekslilerin EVDS değeri piyasa fiyatı gibi davranmıyor (TRT190728T34: her gün aynı artış,
  02.07.2026'da kuponsuz −%5,8), o yüzden `none`. Bazılarının adında "reel" yazmıyor (TRT070727T13, değeri 780);
  onları da kupon kontrolü eliyor.
