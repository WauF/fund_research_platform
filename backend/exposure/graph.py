"""Holding kayıtlarından ağırlık bazı ve para birimi güvenli fon-varlık grafı kurar."""

import logging
from collections.abc import Mapping, Sequence
from typing import Any, Protocol

import networkx as nx

from schemas.holding import FUND_LIKE, AssetType, Holding, Status, WeightBasis


class HoldingAttributes(Protocol):
    """Pydantic'in ``from_attributes`` ile okuyabildiği ORM benzeri holding girdisi."""

    fund_code: str


type HoldingInput = Holding | Mapping[str, Any] | HoldingAttributes
type ReviewRow = tuple[str, str, int]

# Rapor özetinden türetilen artık yaprakların türleri (düğümün "residual" özniteliği).
FUND_LEVEL = "fund_level"  # (FTD − FPD) / FTD: fon düzeyi kalemler; bilinen, holding değil
UNEXPLAINED = "unexplained"  # FPD/FTD − Σw: tablonun açıklamadığı fark; bilinmeyen

LOGGER = logging.getLogger(__name__)


def _validated(value: HoldingInput) -> Holding:
    """Sözlük girdilerini ortak Pydantic Holding şemasından geçir."""
    if isinstance(value, Holding):
        return value
    # DB'deki HoldingRow gibi ORM nesnelerini de aynı veri sözleşmesiyle doğrula.
    return Holding.model_validate(value, from_attributes=not isinstance(value, Mapping))


def _ticker(code: str | None) -> str | None:
    """Raporda basılan işlem kodunu karşılaştırılabilir yap: 'garan.e ' -> 'GARAN'."""
    if not code:
        return None
    return code.strip().upper().removesuffix(".E") or None


def equity_tickers(holdings: Sequence[Holding]) -> dict[str, str]:
    """İşlem kodu -> ISIN; yalnızca ikisini birlikte basan pay satırlarından ve tek anlamlıysa."""
    seen: dict[str, set[str]] = {}
    for holding in holdings:
        ticker = _ticker(holding.instrument_code)
        if holding.asset_type is AssetType.EQUITY and holding.isin and ticker:
            seen.setdefault(ticker, set()).add(holding.isin)
    return {ticker: isins.pop() for ticker, isins in seen.items() if len(isins) == 1}


def node_key(value: HoldingInput, tickers: Mapping[str, str] | None = None) -> str:
    """Bir holding satırını kurallı ve benzersiz düğüm anahtarına çevir.

    tickers: işlem kodu -> ISIN (bkz. equity_tickers). ISIN basmayan bir rapordaki pay, aynı kodu
    ISIN'le basan başka bir satırla aynı düğüme bağlanır (#61: SUA'daki GARAN iki yaprak oluyordu).
    """
    holding = _validated(value)  # Graf kimliği yalnız şemadan geçmiş kayıttan üretilir.
    if holding.asset_type in FUND_LIKE and holding.held_fund_code:  # Fon ve ETF kodla bağlanır.
        return f"FUND:{holding.held_fund_code}"
    if holding.asset_type in {AssetType.CASH, AssetType.DEPOSIT}:  # Nakdi para birimine göre topla.
        return f"CASH:{holding.currency}"
    name = " ".join(holding.name.upper().split())  # Adsız kimlikte boşluk ve harfi normalize et.
    if holding.asset_type is AssetType.REPO:
        # Repo satırı teminatın ISIN'ini taşır, ama varlık tahvil değil kısa vadeli borç vermedir:
        # tahvil düğümüyle birleşirse gecelik borç tahvilin riskini alır (#61).
        return f"REPO:{holding.isin or name}"
    if holding.isin:  # ISIN bulunan varlık değişmeyen uluslararası kimliği kullanır.
        return f"ISIN:{holding.isin}"
    ticker = _ticker(holding.instrument_code)
    if holding.asset_type is AssetType.EQUITY and tickers and ticker in tickers:
        return f"ISIN:{tickers[ticker]}"
    return f"NAME:{name}"


def _node_label(holding: Holding, target: str) -> str:
    """Birleşen düğümlere tek bir satırı sahiplenmeyen, kararlı bir etiket ver."""
    if target.startswith("CASH:"):
        return f"Nakit ve mevduat ({holding.currency})"
    if target.startswith("REPO:"):
        return f"Repo ({holding.isin or holding.name})"
    if holding.asset_type is AssetType.BOND and holding.isin:
        return holding.isin
    return holding.name


def build_graph(holdings: Sequence[HoldingInput]) -> nx.DiGraph:
    """Holding satırlarını doğrula ve kaynak fonlardan hedeflere ağırlıklı graf kur."""
    # Bütün girdileri graf mutasyonundan önce doğrula.
    validated = [_validated(value) for value in holdings]
    review_rows = [
        (holding.fund_code, holding.period_end.isoformat(), holding.row_no)
        for holding in validated
        if holding.status is not Status.OK
    ]

    weight_bases = {holding.weight_basis for holding in validated}  # FPD ve FTD karışımını bul.
    if len(weight_bases) > 1:
        bases = ", ".join(sorted(basis.value for basis in weight_bases))
        raise ValueError(f"Tek grafta farklı weight_basis değerleri karıştırılamaz: {bases}")

    weight_basis = next(iter(weight_bases), None)
    basis_warning = None
    if weight_basis is WeightBasis.PORTFOLIO:
        basis_warning = (
            "Portfolio (FPD) ağırlıkları tanılama için çizilebilir; üretim look-through "
            "hesabında total (FTD) ağırlıkları kullanılmalıdır."
        )
        LOGGER.warning(basis_warning)
    elif weight_basis is WeightBasis.UNKNOWN:
        basis_warning = (
            "Tabanı bilinmeyen ağırlıklar tanılama için çizilebilir; look-through hesabında "
            "kullanılamaz."
        )
        LOGGER.warning(basis_warning)

    review_warning = None
    if review_rows:
        review_warning = (
            "needs_review satırları tanılama için grafa eklendi; doğrulanmadan look-through "
            "hesabında kullanılmamalıdır."
        )
        LOGGER.warning(review_warning)

    lookthrough_ready = weight_basis is WeightBasis.TOTAL and not review_rows

    graph = nx.DiGraph()  # Yönlü graf fonlardan tuttukları varlıklara doğru ilerler.
    graph.graph["weight_basis"] = weight_basis.value if weight_basis else None
    graph.graph["lookthrough_ready"] = lookthrough_ready
    graph.graph["weight_basis_warning"] = basis_warning
    graph.graph["review_rows"] = review_rows
    graph.graph["review_warning"] = review_warning
    tickers = equity_tickers(validated)
    for holding in validated:
        source = f"FUND:{holding.fund_code}"  # Raporu yayımlayan fon kaynak düğümdür.
        target = node_key(holding, tickers)  # Hedef anahtarı ortak kimlik kuralıyla belirlenir.
        period_end = holding.period_end.isoformat()  # Fon tarihi rapor döneminin bitişidir.
        is_linked_fund = holding.asset_type in FUND_LIKE and holding.held_fund_code is not None
        target_kind = "fund" if is_linked_fund else "leaf"  # Bağlı ETF de alt fon gibi açılır.

        current_period = graph.nodes.get(source, {}).get("period_end")
        latest_period = max(filter(None, (current_period, period_end)), default=None)
        graph.add_node(source, kind="fund", period_end=latest_period)  # En yeni dönemi sakla.
        graph.add_node(target, kind=target_kind)  # Hedefin graf rolünü ekle.
        target_data = graph.nodes[target]
        target_data.setdefault("label", _node_label(holding, target))  # İlk kararlı etiketi koru.
        target_data.setdefault("asset_type", holding.asset_type.value)  # API tür bilgisini taşır.
        target_data.setdefault("isin", holding.isin)  # Kimlik bilgisini yaprakta sakla.
        target_data.setdefault("currency", holding.currency)  # Para birimini istemciye hazırla.

        old_weight = graph.get_edge_data(source, target, {}).get("weight", 0.0)
        new_weight = old_weight + float(holding.weight)  # Decimal lot ağırlıklarını float topla.
        graph.add_edge(source, target, weight=new_weight)  # Güncel toplam ağırlığı kaydet.

    for node, data in graph.nodes(data=True):  # Raporu olmayan alt fonları son adımda işaretle.
        data["unresolved"] = data.get("kind") == "fund" and graph.out_degree(node) == 0
        if data.get("kind") == "fund":  # Raporu bulunmayan fonlarda tarih açıkça None kalır.
            data.setdefault("period_end", None)
    return graph
