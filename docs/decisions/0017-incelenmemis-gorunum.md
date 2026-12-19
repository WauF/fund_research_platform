# 0017 — "Henüz incelenmedi" görünümü (0008'in genişletmesi)

- **Tarih:** 2026-12-19
- **Durum:** önerildi (Paket B'nin onayı bekleniyor; #101)
- **Karar verenler:** Ahmet Emre Kurt

## Bağlam
Karar 0008'e göre veriden hesap yapan her şey yalnız incelenmiş ya da sorunsuz (`ok`) run'ları
kullanır. Bu doğru, ama jürinin canlı testinde (#77) sorun çıkarıyor: hiç görmediğimiz bir fon
araştırıldığında birkaç rapor `needs_review` olarak gelir ve 5 dakikada kimse 8 raporu inceleyemez.
İşaretlenen bir alt fon bütün alt ağacını kapatır; kök fonun kendisi işaretlenirse ekran hiçbir
şey göstermez. Temiz bir kurulum IRF'yi bu yüzden %76 açıyordu.

## Karar
- Maruziyet API'si `include_unreviewed=true` ile **inceleme bekleyen run'ları da kullanabilir**
  (`GET /funds/{kod}/exposure`, `GET /funds/{kod}/periods`). Varsayılan `false`: 0008 aynen geçerli.
- Bu görünüm **her zaman taslaktır** ve öyle görünür:
  - `status` her zaman `not_ready`;
  - `warnings` ilk sırada hangi raporların incelenmediğini yazar;
  - her girdi `inputs[].reviewed` ile işaretlidir;
  - ekranda sarı bir bant ve tablo satırlarında "incelenmedi" rozeti vardır.
- Aynı dönemde incelenmiş ve incelenmemiş iki run varsa **incelenmiş olan** kullanılır. Tarih
  seçimi (karar 0004, 0014) değişmez: daha yakın dönem yine önce gelir.
- **Ağırlık tabanı FTD olmayan** (FPD ya da bilinmeyen) bir run bu görünümde de kullanılmaz:
  ağırlıklar FTD ile karışır (karar 0009, 0013). O fon açılmamış kalır.
- Raporda, sunumda ve jüriye söylenen sayılar **yalnız incelenmiş görünümden** gelir. Taslak
  görünüm canlı araştırmanın ağacını hemen göstermek ve neyin incelenmesi gerektiğini görmek
  içindir. Snapshot da yalnız incelenmiş görünümden alınır.

## Değerlendirilen seçenekler
- **Hiçbir şey göstermemek (0008 olduğu gibi)** — artı: yanlış sayı gösterilmez / eksi: canlı
  araştırmada ilk işaretli fon her şeyi kapatır; #77 başarısız olur.
- **İşaretli raporları normal sonuca sessizce katmak** — artı: basit / eksi: doğrulanmamış
  sayılar incelenmiş gibi görünür; kriter 2'nin ("hatalar hesaptan önce yakalanır") tersi.
- **Ayrı, açıkça işaretli bir taslak görünüm** — artı: ağaç hemen görünür, sayıların durumu
  açık, varsayılan değişmez / eksi: iki görünüm arasındaki farkı ekran anlatmalı. **Seçildi.**

## Sonuçları
- Canlı araştırmada kök fon işaretli olsa bile ağaç görünür, işaretli raporlar inceleme ekranına
  bağlanır.
- Taslak görünümün sayıları sonuç tablolarına (#65) girmez.
