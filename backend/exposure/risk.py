"""Look-through yapraklarının haftalık TL getirilerinden kovaryans, korelasyon ve varyans katkısı.

Girdi iki parçadır:
- ``weights``: look-through sonucu yaprak -> fon toplam değerine göre ağırlık (artık satırlar
  hariç, bkz. ``exposure.service.instrument_weights``);
- ``series``: yaprak -> haftalık basit TL getirisi (#60). Tüm seriler aynı hafta sonu tarihlerini
  kullanır; fiyatı olmayan hafta ``None``'dır.

Hesap yalnızca verisi olan yapraklar üzerindedir: σ² = wᵀΣw ve katkılar wᵢ(Σw)ᵢ, toplamları σ²'dir.
Ağırlıklar yeniden ölçeklenmez. Kapsam dışı kalan pay (veri yok, kısa, sabit seri) sonuca ayrıca
yazılır; bu yüzden σ² fonun toplam riski değildir, ona alt ya da üst sınır da değildir.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from math import isfinite, sqrt

import numpy as np

WEEKS_PER_YEAR = 52
MIN_WEEKS = 52  # bir yıldan kısa seriyle kovaryans tahmini yapılmaz
TOP_CORRELATIONS = 20


class SeriesStatus(StrEnum):
    """Bir yaprağın getirisinin nereden geldiği (#60)."""

    OBSERVED = "observed"  # yaprağın kendi fiyatı
    PROXY = "proxy"  # başka bir seri onun yerine (ör. tahvil için DİBS endeksi)
    NONE = "none"  # tahmin yok


class Exclusion(StrEnum):
    """Ağırlığı olan bir yaprağın hesaba neden girmediği."""

    NO_SERIES = "no_series"  # getiri serisi yok ya da durumu none
    SHORT = "short"  # pencerede MIN_WEEKS'ten az gözlem
    CONSTANT = "constant"  # pencerede hiç değişmiyor: sıfır risk değil, bilinmeyen risk


@dataclass(frozen=True)
class ReturnSeries:
    """Bir yaprağın haftalık basit TL getirileri; ``returns[i]``, ``dates[i]``'de biten hafta."""

    dates: tuple[date, ...]
    returns: tuple[float | None, ...]
    status: SeriesStatus
    source: str
    proxy_for: str | None = None

    def __post_init__(self) -> None:
        if len(self.dates) != len(self.returns):
            raise ValueError("dates ve returns aynı uzunlukta olmalı")
        if any(a >= b for a, b in zip(self.dates, self.dates[1:], strict=False)):
            raise ValueError("Tarihler artan sırada ve tekrarsız olmalı")
        if any(r is not None and not isfinite(r) for r in self.returns):
            raise ValueError("Getiri sonlu bir sayı ya da None olmalı")
        if self.status is SeriesStatus.PROXY and not self.proxy_for:
            raise ValueError("Vekil serinin neyin yerine geçtiği yazılmalı (proxy_for)")


@dataclass(frozen=True)
class LeafRisk:
    """Hesaba giren bir yaprağın ağırlığı, oynaklığı ve varyansa katkısı."""

    key: str
    weight: float
    status: SeriesStatus
    source: str
    volatility: float  # haftalık standart sapma
    contribution: float  # wᵢ(Σw)ᵢ; negatif olabilir (riski azaltan pozisyon)
    share: float | None  # contribution / σ²; σ² sıfırsa None


@dataclass(frozen=True)
class CorrelationMatrix:
    """En büyük ağırlıklı yaprakların korelasyonu; ``values[i][j]`` ``keys[i]`` ile ``keys[j]``."""

    keys: tuple[str, ...]
    values: tuple[tuple[float, ...], ...]


@dataclass(frozen=True)
class RiskResult:
    """Kapsanan yaprakların risk tahmini ve kapsam dışı kalanların dökümü."""

    start: date | None
    end: date | None
    weeks: int
    variance: float | None  # haftalık σ²
    volatility: float | None  # haftalık σ
    annual_volatility: float | None  # σ·√52
    total_weight: float  # girdi ağırlıklarının mutlak toplamı
    coverage: dict[SeriesStatus, float]  # durum -> mutlak ağırlık; none = hesaba girmeyenler
    leaves: list[LeafRisk]  # katkıya göre büyükten küçüğe
    excluded: dict[str, Exclusion]
    correlation: CorrelationMatrix
    warnings: list[str] = field(default_factory=list)

    @property
    def covered_weight(self) -> float:
        """Hesaba giren yaprakların mutlak ağırlık toplamı."""
        return sum(abs(leaf.weight) for leaf in self.leaves)


def _clean_weights(weights: Mapping[str, float]) -> dict[str, float]:
    cleaned = {}
    for key, raw in weights.items():
        weight = float(raw)
        if not isfinite(weight):
            raise ValueError(f"Ağırlık sonlu bir sayı olmalı: {key}")
        if weight:
            cleaned[key] = weight
    return cleaned


def _matrix(
    keys: Sequence[str], series: Mapping[str, ReturnSeries]
) -> tuple[list[date], np.ndarray]:
    """Ortak takvim ve hafta x yaprak getiri matrisi; eksik hafta NaN."""
    calendar = sorted({d for key in keys for d in series[key].dates})
    row = {d: i for i, d in enumerate(calendar)}
    matrix = np.full((len(calendar), len(keys)), np.nan)
    for column, key in enumerate(keys):
        for d, value in zip(series[key].dates, series[key].returns, strict=True):
            if value is not None:
                matrix[row[d], column] = value
    return calendar, matrix


def _window(
    keys: Sequence[str], matrix: np.ndarray, min_weeks: int, excluded: dict[str, Exclusion]
) -> tuple[list[str], np.ndarray, np.ndarray]:
    """Tüm serilerin dolu olduğu haftaları seç; yetmezse en çok boşluğu olan seriyi çıkar.

    Örneklem kovaryansı aynı haftalardan hesaplanır, böylece Σ pozitif yarı tanımlı kalır (çift
    çift farklı pencereler bunu bozar). Bir seriyi çıkarmak pencereyi büyütür; sıra belirlidir.
    Sabit seriler de çıkarılır ve pencere kalanlarla yeniden kurulur.
    Döner: kalan anahtarlar, hafta x yaprak getirileri ve seçilen haftaların maskesi.
    """
    columns = list(range(len(keys)))
    while columns:
        complete = ~np.isnan(matrix[:, columns]).any(axis=1)
        if complete.sum() < min_weeks:
            gaps = np.isnan(matrix[:, columns]).sum(axis=0)
            worst = columns[int(np.argmax(gaps))]  # eşitlikte sıralı ilk anahtar
            excluded[keys[worst]] = Exclusion.SHORT
            columns.remove(worst)
            continue
        window = matrix[complete][:, columns]
        constant = [c for i, c in enumerate(columns) if np.ptp(window[:, i]) == 0]
        if not constant:
            return [keys[c] for c in columns], window, complete
        for c in constant:
            excluded[keys[c]] = Exclusion.CONSTANT
            columns.remove(c)
    return [], np.empty((0, 0)), np.zeros(len(matrix), dtype=bool)


def estimate_risk(
    weights: Mapping[str, float],
    series: Mapping[str, ReturnSeries],
    *,
    dates: Sequence[date] | None = None,
    min_weeks: int = MIN_WEEKS,
    top_n: int = TOP_CORRELATIONS,
) -> RiskResult:
    """Verisi olan yapraklar için σ² = wᵀΣw ve katkıları wᵢ(Σw)ᵢ hesapla.

    dates: yalnızca bu haftalar kullanılır (ör. referans tarihte biten 104 hafta). Verilmezse
    serilerin tüm haftaları.
    """
    if min_weeks < 2:
        raise ValueError("min_weeks en az 2 olmalı: tek gözlemle kovaryans tahmin edilemez")
    cleaned = _clean_weights(weights)
    excluded: dict[str, Exclusion] = {}
    candidates = []
    for key in sorted(cleaned):
        found = series.get(key)
        if found is None or found.status is SeriesStatus.NONE:
            excluded[key] = Exclusion.NO_SERIES
        else:
            candidates.append(key)

    calendar, matrix = _matrix(candidates, series)
    if dates is not None:
        keep = set(dates)
        rows = [i for i, d in enumerate(calendar) if d in keep]
        calendar, matrix = [calendar[i] for i in rows], matrix[rows]
    for column, key in enumerate(candidates):
        if np.count_nonzero(~np.isnan(matrix[:, column])) < min_weeks:
            excluded[key] = Exclusion.SHORT
    columns = [i for i, k in enumerate(candidates) if k not in excluded]
    keys, window, rows = _window(
        [candidates[i] for i in columns], matrix[:, columns], min_weeks, excluded
    )
    window_dates = [d for d, ok in zip(calendar, rows, strict=True) if ok]

    total = sum(abs(w) for w in cleaned.values())
    coverage = {status: 0.0 for status in SeriesStatus}
    for key, weight in cleaned.items():
        status = series[key].status if key in keys else SeriesStatus.NONE
        coverage[status] += abs(weight)
    warnings = []
    if excluded:
        share = sum(abs(cleaned[k]) for k in excluded) / total if total else 0.0
        warnings.append(
            f"Fonun %{share * 100:.1f}'i hesaba girmedi ({len(excluded)} yaprak); σ² yalnızca "
            "kalan yaprakların riskidir, fonun toplam riski değildir."
        )
    if not keys:
        return RiskResult(
            None, None, 0, None, None, None, total, coverage, [], excluded,
            CorrelationMatrix((), ()), warnings,
        )  # fmt: skip

    w = np.array([cleaned[k] for k in keys])
    sigma = np.atleast_2d(np.cov(window, rowvar=False, ddof=1))
    marginal = sigma @ w
    contributions = w * marginal
    variance = float(w @ marginal)
    volatility = np.sqrt(np.diag(sigma))
    leaves = [
        LeafRisk(
            key=key,
            weight=float(w[i]),
            status=series[key].status,
            source=series[key].source,
            volatility=float(volatility[i]),
            contribution=float(contributions[i]),
            share=float(contributions[i] / variance) if variance > 0 else None,
        )
        for i, key in enumerate(keys)
    ]
    leaves.sort(key=lambda leaf: (-leaf.contribution, leaf.key))

    top = sorted(range(len(keys)), key=lambda i: (-abs(w[i]), keys[i]))[:top_n]
    corr = sigma[np.ix_(top, top)] / np.outer(volatility[top], volatility[top])
    np.fill_diagonal(corr, 1.0)
    correlation = CorrelationMatrix(
        tuple(keys[i] for i in top),
        tuple(tuple(float(np.clip(v, -1.0, 1.0)) for v in row) for row in corr),
    )
    if len(keys) >= len(window_dates) - 1:
        # Örneklem kovaryansının rankı en fazla hafta-1'dir. wᵀΣw yine geçerlidir, ama tek tek
        # kovaryans ve korelasyonlar bu kadar az gözlemle çok gürültülüdür (IRF: ~140 yaprak).
        warnings.append(
            f"{len(keys)} yaprak için {len(window_dates)} hafta var: kovaryans matrisi tekil, "
            "tek tek korelasyonlar gürültülüdür; en büyük ağırlıklılar gösterilir."
        )
    return RiskResult(
        start=window_dates[0],
        end=window_dates[-1],
        weeks=len(window_dates),
        variance=variance,
        volatility=sqrt(max(variance, 0.0)),
        annual_volatility=sqrt(max(variance, 0.0) * WEEKS_PER_YEAR),
        total_weight=total,
        coverage=coverage,
        leaves=leaves,
        excluded=excluded,
        correlation=correlation,
        warnings=warnings,
    )
