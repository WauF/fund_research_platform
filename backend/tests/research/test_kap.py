"""research.kap against KAP's real answers (trimmed, fetched 2026-12-16). No network."""

import csv
import http.client
import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from research import kap
from research.kap import (
    BASE_URL,
    ISTANBUL,
    Attachment,
    KapClient,
    KapError,
    KapRefused,
    KapReport,
    Response,
    choose_attachment,
    choose_report,
    declared_period,
    parse_directory,
    parse_report_row,
)
from schemas.holding import ReportKind
from storage.models import Revision

ANSWERS = json.loads((Path(__file__).parent / "data" / "kap_answers.json").read_text("utf-8"))
CORPUS = Path(__file__).resolve().parents[3] / "data" / "corpus.csv"
IRF_ID = "4028328c7da7e73c017ee942d99313bd"


def rows(code: str) -> list:
    found = [parse_report_row(code, r["disclosureBasic"]) for r in ANSWERS[code]]
    assert all(found)
    return found


class FakeWeb:
    """Answers URLs from a dict and keeps a clock that only sleep() and requests move."""

    def __init__(self, answers: dict[str, list[Response | Exception]]) -> None:
        self.answers = {BASE_URL + path: list(a) for path, a in answers.items()}
        self.now, self.calls = 1000.0, []

    def get(self, url: str, timeout: float) -> Response:
        self.calls.append((self.now, url))
        queue = self.answers.get(url) or [Response(404, b"")]
        answer = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(answer, Exception):
            raise answer
        return answer

    def sleep(self, seconds: float) -> None:
        self.now += seconds

    def client(self, cache_dir: Path | None = None) -> KapClient:
        return KapClient(cache_dir, get=self.get, sleep=self.sleep, clock=lambda: self.now)


DIRECTORY = {"/tr/YatirimFonlari/ALL": [Response(200, ANSWERS["directory_html"].encode())]}
LISTING = f"/tr/api/disclosure/filter/FILTERYFBF/{IRF_ID}/8aca490d502e34b801502e380044002b/365"
IRF = {**DIRECTORY, LISTING: [Response(200, json.dumps(ANSWERS["IRF"]).encode())]}


# --- what KAP's answers mean -----------------------------------------------------------------


def test_directory_reads_both_id_spellings() -> None:
    # IDY's id is upper case: a lower-case-only pattern lost 13 of our 36 funds.
    assert parse_directory(ANSWERS["directory_html"]) == {
        "IDY": "33E5FED7E70F00EAE0530A4A622B2AEA",
        "IRF": IRF_ID,
    }


def test_a_changed_fund_list_page_is_an_error_not_an_empty_list() -> None:
    with pytest.raises(KapError, match="format changed"):
        parse_directory("<html>Bakım çalışması</html>")


def test_two_funds_with_one_code_are_refused() -> None:
    html = ANSWERS["directory_html"]
    with pytest.raises(KapError, match="two funds with the code IRF"):
        parse_directory(html + html.replace(IRF_ID, IRF_ID[::-1]))


def test_monthly_and_weekly_periods() -> None:
    assert declared_period(2026, 2, "AB") == (
        date(2026, 2, 1),
        date(2026, 2, 28),
        ReportKind.MONTHLY,
    )
    assert declared_period(2026, 39, "HB") == (
        date(2026, 9, 28),
        date(2026, 10, 2),
        ReportKind.WEEKLY,
    )
    assert declared_period(2026, 13, "AB") is None
    assert declared_period(2026, 9, "6A") is None


def test_weeks_match_the_hand_checked_periods_of_the_corpus() -> None:
    """Every weekly AP7 report whose week we worked out by hand, matched by publish time."""
    with open(CORPUS, encoding="utf-8") as f:
        by_hand = [
            (
                datetime.fromisoformat(r["kap_upload_utc"]),
                date.fromisoformat(r["period_start"]),
                date.fromisoformat(r["period_end"]),
            )
            for r in csv.DictReader(f)
            if r["fund_code"] == "AP7"
            and r["report_kind"] == "weekly"
            and r["primary"] != "duplicate"
        ]
    matched = 0
    for report in rows("AP7"):
        for uploaded, start, end in by_hand:
            if timedelta(0) <= report.published_at - uploaded < timedelta(hours=8):
                # 22.09: two disclosures that day, the first had the wrong file attached.
                assert (report.period_start, report.period_end) == (start, end)
                matched += 1
    assert matched >= 4


def test_a_period_that_ends_after_publication_is_not_trusted() -> None:
    row = ANSWERS["AP7"][0]["disclosureBasic"]
    assert parse_report_row("AP7", {**row, "donem": row["donem"] + 1}) is None
    assert parse_report_row("AP7", {**row, "donem": row["donem"] - 15}) is None


def test_unknown_revision_mark_is_not_used() -> None:
    row = ANSWERS["IRF"][0]["disclosureBasic"]
    assert parse_report_row("IRF", {**row, "isChanged": "YENI"}) is None


def test_a_blocked_report_is_listed_as_superseded() -> None:
    # Not dropped: if we stored it before KAP blocked it, it must be retired.
    row = ANSWERS["IRF"][0]["disclosureBasic"]
    blocked = parse_report_row("IRF", {**row, "isBlocked": True})
    assert blocked.revision is Revision.SUPERSEDED
    assert choose_report([blocked], None) is None


def test_publish_time_is_istanbul_time() -> None:
    september = next(r for r in rows("IRF") if r.disclosure_index == 1674568)
    assert september.published_at == datetime(2026, 10, 7, 14, 6, 11, tzinfo=ISTANBUL)
    assert september.published_at.utcoffset() == timedelta(hours=3)


# --- choosing a report (decisions 0004 and 0015) -----------------------------------------------


def test_corrected_report_replaces_the_one_it_corrects() -> None:
    week_37 = [r for r in rows("AP7") if r.period_start == date(2026, 9, 14)]
    assert {r.revision for r in week_37} == {Revision.SUPERSEDED, Revision.CORRECTION}
    assert choose_report(rows("AP7"), date(2026, 9, 18)).disclosure_index == 1666681


def test_only_a_superseded_report_means_no_report() -> None:
    old = [r for r in rows("AP7") if r.revision is Revision.SUPERSEDED]
    assert choose_report(old, date(2026, 9, 18)) is None


def test_root_takes_the_newest_and_sub_funds_the_closest() -> None:
    assert choose_report(rows("IRF"), None).period_end == date(2026, 11, 30)
    assert choose_report(rows("IRF"), date(2026, 10, 2)).period_end == date(2026, 9, 30)
    assert choose_report(rows("AP7"), date(2026, 10, 2)).period_end == date(2026, 10, 2)


# --- the client's manners ----------------------------------------------------------------------


def test_reports_and_requests_are_spaced() -> None:
    web = FakeWeb(IRF)
    reports = web.client().reports("IRF")
    assert [r.disclosure_index for r in reports] == [1706269, 1692783, 1674568]
    times = [t for t, _ in web.calls]
    assert [u.removeprefix(BASE_URL) for _, u in web.calls][0] == "/robots.txt"
    assert all(b - a >= 3 for a, b in zip(times, times[1:], strict=False))


def test_fund_list_is_cached(tmp_path: Path) -> None:
    FakeWeb(IRF).client(tmp_path).reports("IRF")
    web = FakeWeb(IRF)
    web.client(tmp_path).reports("IRF")
    assert not any("YatirimFonlari" in url for _, url in web.calls)


@pytest.mark.parametrize(("days_old", "lists_fetched"), [(0, 0), (3, 1)])
def test_a_fund_newer_than_the_cached_list(tmp_path: Path, days_old, lists_fetched) -> None:
    """A fund KAP added since was reported as not on KAP for up to a week."""
    fetched = datetime.now(UTC) - timedelta(days=days_old, minutes=1)
    record = {"fetched_at": fetched.isoformat(), "funds": {"AAA": "0" * 32}}
    (tmp_path / "fund_directory.json").write_text(json.dumps(record), encoding="utf-8")
    web = FakeWeb(IRF)
    client = web.client(tmp_path)
    if lists_fetched:
        assert len(client.reports("IRF")) == 3
    for _ in range(2):  # a code that really isn't there asks for the list once, not every time
        with pytest.raises(KapError, match="no fund with the code ZZZ"):
            client.reports("ZZZ")
    assert sum("YatirimFonlari" in url for _, url in web.calls) == lists_fetched


def test_known_codes_come_from_a_fresh_list(tmp_path: Path) -> None:
    fetched = datetime.now(UTC) - timedelta(days=3)
    record = {"fetched_at": fetched.isoformat(), "funds": {"AAA": "0" * 32}}
    (tmp_path / "fund_directory.json").write_text(json.dumps(record), encoding="utf-8")
    web = FakeWeb(IRF)
    client = web.client(tmp_path)
    assert {"IRF", "FGS"} <= client.known_codes() and "AAA" not in client.known_codes()
    assert sum("YatirimFonlari" in url for _, url in web.calls) == 1


def test_unknown_fund() -> None:
    with pytest.raises(KapError, match="no fund with the code ZZZ"):
        FakeWeb(IRF).client().reports("ZZZ")


def test_robots_txt_is_obeyed() -> None:
    web = FakeWeb({**IRF, "/robots.txt": [Response(200, b"User-agent: *\nDisallow: /tr/api/")]})
    client = web.client()
    with pytest.raises(KapRefused, match="robots.txt disallows"):
        client.reports("IRF")
    assert not any("/tr/api/" in url for _, url in web.calls)


@pytest.mark.parametrize("status", [403, 429, 666])  # 666: what KAP's firewall really answers
def test_a_refusal_is_not_retried_and_ends_the_session(status: int) -> None:
    web = FakeWeb({**IRF, LISTING: [Response(status, b"<html>")]})
    client = web.client()
    with pytest.raises(KapRefused):
        client.reports("IRF")
    before = len(web.calls)
    with pytest.raises(KapRefused):
        client.reports("IRF")
    assert len(web.calls) == before


def test_timeouts_and_5xx_are_retried_with_longer_pauses() -> None:
    good = IRF[LISTING][0]
    web = FakeWeb({**IRF, LISTING: [TimeoutError("slow"), Response(503, b""), good]})
    assert len(web.client().reports("IRF")) == 3
    times = [t for t, url in web.calls if LISTING in url]
    assert [b - a for a, b in zip(times, times[1:], strict=False)] == [6, 12]


def test_giving_up_is_this_funds_error_not_a_refusal() -> None:
    web = FakeWeb({**IRF, LISTING: [Response(503, b"")]})
    with pytest.raises(KapError, match="3 tries") as caught:
        web.client().reports("IRF")
    assert not isinstance(caught.value, KapRefused)


def test_a_web_page_instead_of_data_is_a_refusal() -> None:
    web = FakeWeb({**IRF, LISTING: [Response(200, b"\n<!DOCTYPE html><html>engel</html>")]})
    with pytest.raises(KapRefused, match="with a web page"):
        web.client().reports("IRF")


def test_other_junk_instead_of_json_is_this_funds_error() -> None:
    web = FakeWeb({**IRF, LISTING: [Response(200, b"")]})
    with pytest.raises(KapError, match="expected JSON") as caught:
        web.client().reports("IRF")
    assert not isinstance(caught.value, KapRefused)


def test_attachment_gives_the_file_we_had_picked_by_hand() -> None:
    detail = "/tr/api/notification/attachment-detail/1674568"
    answer = Response(200, json.dumps(ANSWERS["attachment_1674568"]).encode())
    september = next(r for r in rows("IRF") if r.disclosure_index == 1674568)
    found = FakeWeb({detail: [answer]}).client().attachment(september)
    with open(CORPUS, encoding="utf-8") as f:
        by_hand = next(r["kap_url"] for r in csv.DictReader(f) if r["fund_code"] == "IRF")
    assert found.url == by_hand


def test_a_report_without_exactly_one_pdf_is_an_error() -> None:
    detail = "/tr/api/notification/attachment-detail/1674568"
    september = next(r for r in rows("IRF") if r.disclosure_index == 1674568)
    empty = Response(200, json.dumps([{"attachments": None}]).encode())
    with pytest.raises(KapError, match=r"can't tell which PDF is the report \(none\)"):
        FakeWeb({detail: [empty]}).client().attachment(september)


def test_a_cut_off_reply_is_retried() -> None:
    cut = http.client.IncompleteRead(b"[{", 900)
    web = FakeWeb({**IRF, LISTING: [cut, IRF[LISTING][0]]})
    assert len(web.client().reports("IRF")) == 3


def test_a_changed_answer_format_is_this_funds_error() -> None:
    row = {"disclosureBasic": {"disclosureIndex": 1}}
    web = FakeWeb({**IRF, LISTING: [Response(200, json.dumps([row]).encode())]})
    with pytest.raises(KapError, match="changed format"):
        web.client().reports("IRF")
    detail = "/tr/api/notification/attachment-detail/1674568"
    september = next(r for r in rows("IRF") if r.disclosure_index == 1674568)
    answer = Response(200, json.dumps([{"attachments": [{"id": "x"}]}]).encode())
    with pytest.raises(KapError, match="changed format"):
        FakeWeb({detail: [answer]}).client().attachment(september)


@pytest.mark.parametrize(
    ("code", "extra"), [("IRB", "IRB_2026.09A.pdf"), ("DLY", "DLY_2026.09 FTD.pdf")]
)
def test_a_second_attached_pdf(code: str, extra: str) -> None:
    """Both are real (disclosures 1674212, 1672021); the usual name is what we'd picked by hand."""
    report = next(r for r in rows("IRF") if r.disclosure_index == 1674568)
    report = KapReport(**{**report.__dict__, "fund_code": code})
    main = Attachment("a", f"{code}_2026.09.pdf")
    other = Attachment("b", extra)
    chosen = choose_attachment(report, [other, main])
    assert (chosen.file_id, chosen.ignored) == ("a", (extra,))
    with pytest.raises(KapError, match="can't tell"):
        choose_attachment(report, [other, Attachment("c", "rapor.pdf")])
    with pytest.raises(KapError, match="can't tell"):
        choose_attachment(report, [main, Attachment("c", main.file_name)])


def test_a_report_far_from_the_reference_date_is_not_used() -> None:
    assert choose_report(rows("IRF"), date(2027, 1, 10)).period_end == date(2026, 11, 30)
    assert choose_report(rows("IRF"), date(2027, 1, 15)) is None


@pytest.mark.parametrize("delay", [0, 0.5, -3, float("nan"), float("inf")])
def test_the_client_itself_refuses_to_be_fast(delay: float) -> None:
    with pytest.raises(ValueError, match="at least 1 second"):
        KapClient(delay=delay)


def test_redirects_follow_the_same_rules() -> None:
    target = "/tr/api/new-listing"
    moved = {LISTING: [Response(302, b"", target)], target: IRF[LISTING]}
    web = FakeWeb({**IRF, **moved})
    assert len(web.client().reports("IRF")) == 3
    times = [t for t, _ in web.calls]
    assert all(b - a >= 3 for a, b in zip(times, times[1:], strict=False))

    robots = Response(200, b"User-agent: *\nDisallow: /tr/api/new-listing")
    web = FakeWeb({**IRF, **moved, "/robots.txt": [robots]})
    with pytest.raises(KapRefused, match="robots.txt disallows"):
        web.client().reports("IRF")
    assert not any(target in url for _, url in web.calls)


@pytest.mark.parametrize("target", ["https://www.kap.org.tr/x", "https://kap.org.tr.evil.com/x"])
def test_never_redirected_to_another_host(target: str) -> None:
    web = FakeWeb({**IRF, LISTING: [Response(302, b"", target)]})
    with pytest.raises(KapRefused, match="another host"):
        web.client().reports("IRF")
    assert all(url.startswith(BASE_URL + "/") for _, url in web.calls)


def test_endless_redirects_end() -> None:
    web = FakeWeb({**IRF, LISTING: [Response(302, b"", LISTING)]})
    with pytest.raises(KapError, match="too many redirects"):
        web.client().reports("IRF")


@pytest.mark.parametrize("robots", [Response(403, b""), Response(200, b"<html>engel</html>")])
def test_unreadable_robots_txt_means_no(robots: Response) -> None:
    with pytest.raises(KapRefused):
        FakeWeb({**IRF, "/robots.txt": [robots]}).client().reports("IRF")


def test_kaps_own_robots_txt_redirect_means_no_rules() -> None:
    """What KAP answers today: 307 to /en/robots.txt, which is a 404."""
    web = FakeWeb({**IRF, "/robots.txt": [Response(307, b"", "/en/robots.txt")]})
    assert len(web.client().reports("IRF")) == 3


def test_a_half_readable_fund_list_is_an_error_and_not_cached(tmp_path: Path) -> None:
    html = ANSWERS["directory_html"].replace(
        '\\"fundCode\\":\\"IDY', '\\"x\\":{},\\"fundCode\\":\\"IDY'
    )
    assert html != ANSWERS["directory_html"]
    web = FakeWeb({**IRF, "/tr/YatirimFonlari/ALL": [Response(200, html.encode())]})
    with pytest.raises(KapError, match="some funds can't be read"):
        web.client(tmp_path).reports("IRF")
    assert list(tmp_path.iterdir()) == []


def test_a_damaged_cache_is_fetched_again(tmp_path: Path) -> None:
    (tmp_path / "fund_directory.json").write_text('{"fetched_at": "2026-', encoding="utf-8")
    assert len(FakeWeb(IRF).client(tmp_path).reports("IRF")) == 3


@pytest.mark.parametrize("path", ["/tr/YatirimFonlari/", "/tr/api/"])
def test_robots_txt_covers_the_very_first_request(path: str, tmp_path: Path) -> None:
    """The first request used to be checked as if it were robots.txt itself."""
    if path == "/tr/api/":  # warm fund list: the listing is then the first request
        FakeWeb(IRF).client(tmp_path).reports("IRF")
    rules = Response(200, f"User-agent: *\nDisallow: {path}".encode())
    web = FakeWeb({**IRF, "/robots.txt": [rules]})
    with pytest.raises(KapRefused, match="robots.txt disallows"):
        web.client(tmp_path).reports("IRF")
    assert [url for _, url in web.calls] == [f"{BASE_URL}/robots.txt"]


def test_a_refusal_with_a_location_is_not_followed() -> None:
    web = FakeWeb({**IRF, "/robots.txt": [Response(429, b"", "/elsewhere")]})
    with pytest.raises(KapRefused):
        web.client().reports("IRF")
    assert len(web.calls) == 1


class ShortReply:
    """A server that promises more than it sends; read(n) does not complain."""

    status, headers = 200, {"Content-Length": "2000000"}

    def read(self, n: int) -> bytes:
        return b"%PDF-1.4 half of it"

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        pass


def test_a_short_body_is_a_cut_off_reply(monkeypatch) -> None:
    monkeypatch.setattr(kap._OPENER, "open", lambda request, timeout: ShortReply())
    with pytest.raises(http.client.IncompleteRead):
        kap.http_get(BASE_URL, 1)


def test_a_fund_without_a_readable_id_is_an_error() -> None:
    html = ANSWERS["directory_html"].replace("33E5FED7E70F00EAE0530A4A622B2AEA", "33E5")
    with pytest.raises(KapError, match="some funds can't be read"):
        parse_directory(html)
    company = '{\\"title\\":\\"X A.Ş.\\",\\"fundCode\\":\\"3651\\",\\"fundOid\\":null}'
    assert "3651" not in parse_directory(ANSWERS["directory_html"] + company)


def test_the_usual_name_must_be_of_the_reports_month() -> None:
    report = next(r for r in rows("IRF") if r.disclosure_index == 1674568)
    august, other = Attachment("a", "IRF_2026.08.pdf"), Attachment("b", "rapor.pdf")
    with pytest.raises(KapError, match="can't tell"):
        choose_attachment(report, [august, other])


def test_a_week_that_starts_next_year_is_not_guessed() -> None:
    assert declared_period(2026, 52, "HB")[0] == date(2026, 12, 28)
    assert declared_period(2026, 53, "HB") is None


def test_a_web_page_is_recognised_behind_a_byte_order_mark() -> None:
    page = Response(200, b"\xef\xbb\xbf<!DOCTYPE html><html>engel</html>")
    for path in (LISTING, "/robots.txt"):
        with pytest.raises(KapRefused):
            FakeWeb({**IRF, path: [page]}).client().reports("IRF")


def test_the_fund_list_is_read_as_json_not_as_text() -> None:
    spaced = ANSWERS["directory_html"].replace('\\"fundCode\\":', '\\"fundCode\\" : ')
    assert parse_directory(spaced) == parse_directory(ANSWERS["directory_html"])
