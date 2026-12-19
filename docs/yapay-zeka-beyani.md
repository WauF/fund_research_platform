# Yapay zekâ kullanımı beyanı (#73)

Spesifikasyon, yapay zekâ yardımının açıkça beyan edilmesini istiyor. Her paket kendi bölümünü
yazar; ekip içerikten sorumludur ve her değişiklik bir arkadaşın incelemesinden geçerek `main`'e
girer (2 onay, zorunlu CI kontrolleri).

## Ürünün içinde

- **Çıkarım:** standart şablon dışındaki raporlarda tabloyu bir LLM satırlara çevirir; sayıları
  ve sonucu kod doğrular (sunumun 9. slaytı). `backend/tests/recorded/` altındaki kayıtlı cevaplar
  bir API'den değil, **bir Claude oturumunda elle** üretildi (`model: manual/claude-…`). Test verisi
  olarak kullanılırlar, doğruluk kanıtı olarak değil; gerçek model ölçümü #56'dadır.
- Look-through, risk ve tüm hesaplar deterministik koddur; LLM hesap yapmaz.

## Paket C — Ahmet Emre Kurt

> **Taslak — Ahmet onaylayacak/düzeltecek.**

- Backend API (`backend/app/`), depolama ve migration'lar (`backend/storage/`,
  `backend/migrations/`), CI/CD (`.github/`, `deploy/`, `docker-compose.yml`) ve frontend
  (`frontend/`) için **Claude Code (Anthropic)** kod yazımında, testlerde, PR açıklamalarında ve
  dokümantasyonda kullanıldı. Örnekler: araştırma job API'si ve ekranı, `as_of`, review kararlarının
  import'u, düzeltmelerin yeniden doğrulanması, snapshot'lar, provenance, risk ekranı, bu belge.
- Arkadaşların PR'larının (#84, #85, #86, #87) incelenmesinde bulguları çıkarmak için Claude Code
  kullanıldı; yorumlar gönderilmeden önce tek tek okundu.
- Üretilen her değişiklik testlerle (pytest, typecheck, lint, CI) ve elle kontrol edildi; kararlar
  ve sorumluluk ekibe aittir.

## Paket A — Mehmet Akif Çavuş

> Akif yazacak.

## Paket B — Yusuf Eren Nalbant

> Yusuf yazacak.

## Sunum ve rapor

Ekim sunumunun hazırlanmasında Claude kullanıldı (16. slayt). Final raporu ve fragman için
kullanım burada güncellenecek (#74).
