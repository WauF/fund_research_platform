# 0015 — KAP raporları koddan bulunur ve indirilir

- **Tarih:** 2026-12-16
- **Durum:** önerildi (Paket B ve C'nin onayı bekleniyor; [0005](0005-kap-elle-indirme.md)'in yerine geçer)
- **Karar verenler:** Mehmet Akif Çavuş

## Bağlam
Spesifikasyonun final kapsamı tekrarlanabilir bir keşif ve indirme yolu istiyor ("repeatable
discovery and retrieval path"); danışman 1 Aralık'ta bunu fon kodundan başlayan tam zincir olarak
tarif etti ve düşük hacimli çekmeyi uygun buldu (görüşme notu, yazılı onay yok). 0005 otomatik aracı
`robots.txt` yasağı yüzünden dışlamıştı. 16.12'de bakıldığında:

- `kap.org.tr/robots.txt` artık yok (404), yani yayımlanmış bir tarama kuralı yok.
- `www.kap.org.tr` betikten gelen isteği güvenlik duvarı sayfasıyla (HTTP 666) reddediyor;
  `kap.org.tr` kendini açıkça tanıtan istemciye normal cevap veriyor.
- **Telif ve çekince bildirimi** içeriğin MKK'nın yazılı izni olmadan kopyalanmasını, çoğaltılmasını,
  dağıtılmasını ve ileride kullanılmak üzere saklanmasını yasaklıyor. Bu, elle indirme için de
  geçerli; danışmanın onayı MKK'nın izni yerine geçmez. Ayrıntı ve açık işler:
  [kullanım koşulları notu](../notes/kap-tefas-kullanim-kosullari.md).

## Karar
`research/kap.py` raporu KAP'ın kendi sitesinin kullandığı adreslerden bulur:
fon kodu → fon kimliği → portföy dağılım raporları listesi → ek → PDF.

- **Nezaket kodda zorunlu:** istekler sıralı ve en az 3 sn aralıklı (CLI 1 sn'nin altını kabul
  etmez); aynı anda tek araştırma çalışır; `robots.txt` her oturumda okunur ve uyulur; yönlendirme
  başka sunucuya izlenmez. Reddedilme (403, 429, 666 ya da veri yerine web sayfası) oturumu bitirir.
  Yalnızca geçici hatalar yeniden denenir (bağlantı, yarım cevap, 5xx). Reddi aşmak için proxy ya da
  kimlik değiştirme yok.
- **Aynı dosya iki kez indirilmez.** KAP dosya kimliği içeriği değişmeden sabittir; bilinen kimlik
  depodan, `data/raw/` içindeki dosya diskten okunur.
- **Dönem KAP'ın beyanıdır**, PDF başlığından tahmin edilmez: `AB` ay, `HB` hafta (yılın ilk
  pazartesisinden sayılır; AP7'nin elle çözülen haftalarıyla birebir). KAP kaydı olan dokümanda
  exposure da bu dönemi kullanır, run daha önce elle başka tarihlenmiş olsa bile; inceleme kararları
  korunur. Raporun ilk satırları başka bir dönem söylüyorsa run `wrong_period` ile incelemeye düşer
  (bütün şablonlarda).
- **Yanlış ek kabul edilmez.** Standart raporun başlığındaki fon kodu farklıysa rapor çıkarılmaz.
  Diğer şablonlarda ilk satırlarda fonun kodu ya da KAP'taki adı yoksa run `fund_not_named` ile
  incelemeye düşer. Aynı PDF bir fonun iki ayrı döneminin raporu olamaz; ikincisi hata verir.
  Birden fazla PDF ekliyse KAP'ın olağan adlı dosyası (`IRB_2026.09.pdf`, dönemin ayıyla) okunur,
  diğerleri çıktıda yazılır; ayırt edilemiyorsa hata verilir.
- **Düzeltilen rapor:** KAP eskisini `DUZELTILEN`, yenisini `DUZENLENEN` diye işaretler. İkisi de
  saklanır ve okunabilir kalır; hesaplar eskisini kullanmaz (`document_sources.revision`). Yenisi
  incelemeden geçene kadar, inceleme bekleyen her rapor gibi (0008), referans tarihe en yakın başka
  başarılı rapor kullanılır; yoksa fon açılmamış görünür. Aynı dönemin geçerli iki raporundan son
  yayımlanan kullanılır. KAP'ın engellediği rapor da eskisi sayılır.
- **Alt fonlar** en ağırdan başlayarak, look-through eşiğine (0002) kadar ve kökün referans tarihine
  göre (0004) izlenir. Eşik her yola ayrı uygulanır, look-through'daki gibi. En yakın rapor 45 günden
  uzaksa ne burada ne exposure hesabında kullanılır. İnceleme bekleyen raporun alt fonları da
  çekilir.
- **Saklanan ağırlık da doğrulanır.** Standart şablon FTD oranını ayrı sütunda basar ve o saklanır;
  değer / FTD ile tutmayan satır `total_weight_mismatch` alır (Eylül corpus'unda hiç yok).

LLM yalnızca tablo satırlarını kopyalar. Hangi raporun kullanılacağına, hangi fonun çekileceğine ve
sonucun geçerli olup olmadığına kod karar verir.

## Değerlendirilen seçenekler
- **Elle indirme (0005)** — artı: istek yok / eksi: final kapsamı karşılamıyor, haftalar elle çözülüyor
- **Tarayıcı otomasyonu** — eksi: ağır, kırılgan; aynı JSON'u dolaylı yoldan okur
- **Proxy rotasyonu** — elendi: KAP'ın reddini aşmak olurdu

## Sonuçları
- Bir fon kodu yeterli: `uv run python -m scripts.research_fund IRF`. Yarıda kalan çalışma aynı
  komutla sürer.
- KAP sayfa biçimini değiştirirse araç boş liste değil hata verir.
- 2027'de haftaların yine ilk pazartesiden (4 Ocak) sayılacağını varsayıyoruz. Yayım tarihi kontrolü
  yalnızca henüz bitmemiş ya da 62 günden eski bir dönemi yakalar; birkaç haftalık kaymayı yakalamaz.
  2026'nın 53. haftası belirsiz olduğu için okunmaz. **Ocak'taki ilk haftalık raporla kontrol
  edilmeli.**
- FGS (GMSTR) KAP'ın fon listesinde yok; kimliği `EXTRA_FUND_IDS` içinde.
