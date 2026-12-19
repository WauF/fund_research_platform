# Önemli hatalar (taslak, #58)

Final raporundaki "material failures" tablosunun taslağı: ne yanlış gitti, nasıl fark ettik, IRF'nin ne
kadarına dokunuyor. Yüzdeler IRF'nin toplam değerine göre, temiz bir yüklemedeki yol ağırlıklarından
hesaplandı (16.12, #79'daki 16 kararla). Held-out raporlardan örnek yok; onlar etiketlerden sonra eklenir.

## Bizim hatalarımız
| Ne oldu | Nasıl fark ettik | IRF'deki payı | Durum |
|---|---|---|---|
| GMSTR (gümüş BYF'si) SUA ve USY'de hisse sayıldı, FGS hiç açılmadı | Denetimde, elle | %0,147 | Düzeltildi; artık `type_mismatch` olarak işaretleniyor (#82) |
| 156 vadeli işlem satırının değeri 0 TL okundu (7 rapor). **76'sı elle doğrulanmış gold satırlarıydı**, orada da 0 kalmış | Hata tablosu testini yazarken | %0 (ağırlıkları 0), ama risk hesabında pozisyon büyüklüğü yoktu | Düzeltildi; 76 gold satırı PDF'le yeniden doğrulandı (17.12, #80) |
| PBI'de 7 fonun ISIN'i kayboldu (satırın ortasında bölünmüş) | Yeni ISIN kontrolü ilk çalıştığında | < %0,03 (PBI'nin tamamı) | Düzeltildi (#82) |
| USY'nin yanlış haftası kullanıldı; IRF, TPC, ECA, IDY elle haftalık yazıldı, KAP'ta aylık | KAP'ın bildirim listesiyle karşılaştırınca | USY %0,284; IRF'de referans tarih | Kod KAP'ın dönemini kullanıyor; elle yazılan tarihler duruyor (#59) |

## Okuma hataları (OCR)
| Ne oldu | Nasıl fark ettik | IRF'deki payı | Durum |
|---|---|---|---|
| NJR: `TRT131032T13`, `TRT131032113` okundu ve **kontrol hanesinden geçti** | İki farklı çözünürlükte OCR karşılaştırınca | %0,055 | Görüntüye bakılarak elle düzeltildi; otomatik yakalanmıyor |
| NJR: bir satırın ağırlığı `1,17` yerine `117` okundu, satır alınamadı | Satır dönüştürülemedi, toplam tutmadı | %0,013 | Açıklanmamış olarak duruyor, tahmin edilmedi |

## Raporun kendi hataları
| Ne oldu | Nasıl fark ettik | IRF'deki payı | Durum |
|---|---|---|---|
| EIB: yüzde sütununa kesir basılmış (0,43 = %43) | Ağırlık, değer / toplamla uyuşmadı | %0,781 | Ağırlık değerden hesaplandı, insan onayladı |
| BGP: bir mevduatın FPD'si 6,05 basılmış, doğrusu 5,71 | Aynı kontrol | %0,606 | Saklanan FTD (5,72) doğru, insan onayladı |
| ZBJ: satırlar portföyün %97,82'si, kalan %2,18 hiçbir satırda yok | Satır toplamı | ≈ %0,19 | Eksik olarak gösteriliyor |
| NLK: EUR nakdi hem tabloda hem hazır değerlerde | Satırlar toplamı %20 aştı | %0,017 | Satır korundu (gerçek maruziyet), notla çözüldü |
| TPC: oran USD tutardan hesaplanmış (0,02, doğrusu 0,79) | Ağırlık kontrolü | < %0,001 | İnsan onayladı |
| GTM: bir MPARK lotu oransız basılmış, satır düştü | Satır dönüştürülemedi | %0 (IRF'nin altında değil; GTM'nin %0,004'ü) | Tahmin edilmedi |

## Ne öğrendik
- **Toplam kontrolü tek başına yetmez.** Küçük satırın kaybını, 0 ağırlıklı satırın yanlış değerini ve doğru
  sayılı satırın yanlış kimliğini görmez. Üçü de başımıza geldi; üçü için de ayrı kontrol yazıldı.
- **Elle kontrol de yanılır.** Gold'daki 76 satır taslaktaki sıfırla önümüze geldi ve onaylandı. Held-out
  etiketleri bu yüzden boş sayfadan yazılıyor.
- **Kontrol hanesi OCR'a karşı güvence değil.**
