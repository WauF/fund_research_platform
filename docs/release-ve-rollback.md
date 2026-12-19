# Release, deploy ve rollback (#72, #100)

Spesifikasyonun "Delivery" maddesi ve başarı kriteri 7: sürümlenmiş bir build'i izole bir test
ortamına otomatik deploy etmek, çalıştığını kontrol etmek ve **önceki çalışan sürüme dönüşü
göstermek**. Workflow'lar hazır (`release.yml`, `deploy.yml`, `deploy/smoke.sh`); bu belge onları
hangi sırayla, kimin çalıştıracağını yazar.

## Parçalar

| Parça | Ne yapar |
|---|---|
| `release.yml` | `main`'e CI'dan geçen her push için `api` ve `web` imajlarını `sha-<commit>` etiketiyle GHCR'a koyar. Bir `v*` tag'i için aynı imajları sürüm etiketiyle (`v0.9.0`) koyar. |
| `deploy.yml` | Elle çalışır (*Actions → Deploy → Run workflow*): sürüm (`v0.9.0` ya da `sha-…`) ve ortam (`runner` ya da `team-laptop`). CI'ı geçmemiş bir commit deploy edilmez. |
| `deploy/compose.test.yml` | Test ortamı: compose projesi `fund-test`, kendi portları (13000, 18000, 15432, 18333), kendi volume'ları. Geliştirme stack'ine dokunmaz. |
| `deploy/smoke.sh` | Çalışan sürüm istenen sürüm mü; web cevap veriyor mu; corpus yüklü mü; IRF'nin PDF'i inceleme ekranına geliyor mu; look-through çalışıyor mu. Review kararlarını yükleyen sürümlerde IRF'nin kapsaması beklenen değerin altında olmamalı (#99). |

`runner` ortamı her şeyi işten sonra siler: deploy'un çalıştığını gösterir ama **rollback'i
göstermez**, çünkü dönülecek çalışan bir şey kalmaz. Rollback için kalıcı ortam gerekir:
`team-laptop`, yani bir laptopa bağlanan self-hosted runner.

## Bir kez: kalıcı ortamı hazırlamak

1. **Repo private olmalı** (repo sahibi, *Settings → General → Danger Zone*). Public bir repoda
   yabancı birinin PR'ı self-hosted runner'da kod çalıştırabilir; repo ayrıca KAP PDF'lerini içerir.
2. Demo laptopunda Docker, `jq` ve `gh` kurulu olmalı.
3. *Settings → Actions → Runners → New self-hosted runner* adımlarıyla runner'ı kurun, etiketler:
   `self-hosted`, `fund-test`. Runner'ı servis olarak çalıştırın ki laptop yeniden açılınca dönsün.
4. GHCR imajları public değilse laptopta bir kez `docker login ghcr.io` yapın (paket okuma izni).

## Prova: v0.9.0 → v0.9.1 → geri (Yılbaşından önce)

Her adımın workflow çalıştırma linkini #100'e yazın.

1. **v0.9.0:** `main`'den tag (`git tag v0.9.0 && git push origin v0.9.0`). `release.yml`
   imajları kurar. *Deploy*: `v0.9.0`, `team-laptop`. Kontrol:
   - http://127.0.0.1:13000 açılıyor; `curl -s 127.0.0.1:18000/health` → `"version": "v0.9.0"`;
   - inceleme ekranında bir karar verin ya da bir araştırma başlatın: **dönüşte bu veri kalmalı**.
2. **v0.9.1:** küçük ama görünür bir değişiklik `main`'e girsin (en iyisi bir migration içeren bir
   PR: o zaman şema geri alma da prova edilir). Tag `v0.9.1`, *Deploy*: `v0.9.1`, `team-laptop`.
   `/health` → `v0.9.1`.
3. **Rollback:** *Deploy*: `v0.9.0`, `team-laptop`. Workflow:
   - veritabanının migration'ı `v0.9.0`'ın bilmediği bir sürümdeyse önce **çalışan** sürümün
     `downgrade()`'ini çalıştırır (db-migrations kuralı: geri alma kodu yalnız yeni imajda var);
   - `v0.9.0`'ı başlatır, corpus'u ve review kararlarını yeniden yükler (ikisi de idempotent);
   - smoke testini `v0.9.0` için çalıştırır.

   Kontrol: `/health` → `v0.9.0`; 1. adımdaki veri yerinde. Downgrade bir şey silmişse
   (`DATA LOSS:` satırı olan bir migration) bunu not edin.
4. **İleri:** tekrar `v0.9.1` deploy edin; upgrade yeniden çalışmalı.

Bir şey ters giderse elle prosedür: `.claude/skills/db-migrations/SKILL.md`, "Rollback procedure"
(önce `pg_dump` yedeği, sonra Path A / B / C).

## v1.0.0 (7 Ocak)

Feature freeze'den (4 Ocak) sonra yalnız düzeltmeler. 7 Ocak'ta `main`'den `v1.0.0` tag'i, aynı
yoldan `team-laptop`'a deploy, smoke testi yeşil. Jüri demosu bu sürümde, `DEFAULT_AS_OF=2026-09-30`
ile (incelenmiş Eylül verisi) ve sonunda bir canlı araştırmayla (#77) yapılır.
