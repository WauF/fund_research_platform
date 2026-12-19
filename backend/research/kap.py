"""Find and fetch a fund's portfolio reports on KAP (decision 0015, replaces hand downloads, 0005).

Fund code -> KAP fund id -> list of portfolio reports -> attachment -> PDF. Every step is a plain
GET of what the KAP site itself loads; nothing is guessed from page layout except the fund list,
which is read from the JSON embedded in the "Tüm Fonlar" page.

Manners, enforced here and not left to the caller:
- one request at a time, at least `delay` seconds apart, with a User-Agent that says what we are;
- robots.txt is read first; a path it disallows is never requested. Redirects are followed by us,
  hop by hop under the same rules, and never to another host;
- a refusal (403, 429, or a web page where data was asked for, which is how KAP's firewall answers)
  stops the whole session (KapRefused). We don't retry it, change identity or look for a proxy to
  get past it. Only transient failures are retried: no connection, a cut-off reply, 5xx.

Nothing here touches the database: research.chain decides what to fetch and what to do with it.
"""

from __future__ import annotations

import http.client
import json
import re
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path

from schemas.holding import ReportKind
from storage.models import Revision
from storage.sources import MAX_GAP_DAYS

# KAP's public address; the links in data/corpus.csv (collected by hand) use it too.
# A refusal (403, 429, 666 or an HTML page instead of data) ends the session: see 0015.
BASE_URL = "https://kap.org.tr"
USER_AGENT = "academic-fund-research/1.0 (low volume)"
PORTFOLIO_REPORT = "8aca490d502e34b801502e380044002b"  # KAP's id of "Portföy Dağılım Raporu"
ISTANBUL = timezone(timedelta(hours=3))  # KAP prints local time; Türkiye has no DST since 2016
DIRECTORY_MAX_AGE = timedelta(days=7)
MIN_DELAY = 1.0
MAX_REDIRECTS = 3
MAX_PDF_BYTES = 50 * 1024 * 1024

# Funds missing from KAP's fund list, read from one of their own disclosures. FGS (exchange code
# GMSTR) is in neither form there; its id is in disclosure 1670727.
EXTRA_FUND_IDS = {"FGS": "33E5FED811B100EAE0530A4A622B2AEA"}


class KapError(Exception):
    """This fund or report could not be read. Other funds may still work."""


class KapRefused(KapError):
    """KAP refused us, or robots.txt disallows the path: stop, don't work around it."""


@dataclass(frozen=True)
class KapReport:
    """One portfolio report as KAP lists it. The period is the one declared to KAP."""

    fund_code: str
    disclosure_index: int
    published_at: datetime
    period_start: date
    period_end: date
    report_kind: ReportKind
    revision: Revision
    fund_name: str = ""

    @property
    def url(self) -> str:
        return f"{BASE_URL}/tr/Bildirim/{self.disclosure_index}"


@dataclass(frozen=True)
class Attachment:
    file_id: str
    file_name: str
    ignored: tuple[str, ...] = ()  # other PDFs of the same disclosure, by name

    @property
    def url(self) -> str:
        return f"{BASE_URL}/tr/api/file/download/{self.file_id}"


@dataclass(frozen=True)
class Response:
    status: int
    body: bytes
    location: str | None = None  # where a redirect points


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs) -> None:
        return None  # urllib then raises HTTPError with the 3xx status


_OPENER = urllib.request.build_opener(_NoRedirect)


def http_get(url: str, timeout: float) -> Response:
    request = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, "Accept-Language": "tr"}
    )
    try:
        with _OPENER.open(request, timeout=timeout) as reply:
            body = reply.read(MAX_PDF_BYTES + 1)
            declared = reply.headers.get("Content-Length")
            # read(n) returns a short body without complaint when the connection drops.
            if declared and len(body) < min(int(declared), MAX_PDF_BYTES + 1):
                raise http.client.IncompleteRead(body, int(declared) - len(body))
            return Response(reply.status, body)
    except urllib.error.HTTPError as exc:
        with exc:  # the status decides; an error page is not worth reading
            return Response(exc.code, b"", exc.headers.get("Location"))


class KapClient:
    def __init__(
        self,
        cache_dir: Path | None = None,
        *,
        delay: float = 3.0,
        timeout: float = 60,
        retries: int = 2,
        get: Callable[[str, float], Response] = http_get,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if not MIN_DELAY <= delay < float("inf"):  # also refuses nan
            raise ValueError(f"delay must be at least {MIN_DELAY:g} second (decision 0015)")
        self.cache_dir = cache_dir
        self.delay, self.timeout, self.retries = delay, timeout, retries
        self._get, self._sleep, self._clock = get, sleep, clock
        self._last: float | None = None
        self._robots: urllib.robotparser.RobotFileParser | None = None
        self._refused: KapRefused | None = None
        self._directory: dict[str, str] | None = None
        self._stale = False  # the cached list is old enough to miss a new fund
        self.requests = 0  # reported with the result: the volume we caused

    # --- transport -----------------------------------------------------------------------------

    def _request(self, url: str) -> Response:
        """One polite request; transient failures are retried with a growing pause."""
        if self._refused:
            raise self._refused
        for attempt in range(self.retries + 1):
            if self._last is not None:
                wait = self.delay * 2**attempt - (self._clock() - self._last)
                if wait > 0:
                    self._sleep(wait)
            self.requests += 1
            try:
                reply = self._get(url, self.timeout)
            # URLError, timeout, connection reset; a reply that was cut off
            except (OSError, http.client.HTTPException) as exc:
                error = f"{type(exc).__name__}: {exc}"
            else:
                if reply.status not in (500, 502, 503, 504):
                    return reply
                error = f"HTTP {reply.status}"
            finally:
                self._last = self._clock()
        raise KapError(f"KAP did not answer {url} ({error}, {self.retries + 1} tries)")

    def _allowed(self, url: str) -> bool:
        if self._robots is None:
            robots = f"{BASE_URL}/robots.txt"
            reply = self._request(robots)
            for _ in range(MAX_REDIRECTS):  # KAP sends it to /en/robots.txt
                if not (300 <= reply.status < 400 and reply.location):
                    break
                robots = self._same_host(robots, reply.location)
                reply = self._request(robots)
            rules = urllib.robotparser.RobotFileParser()
            if reply.status == 200 and not _is_web_page(reply.body):
                rules.parse(reply.body.decode("utf-8-sig", "replace").splitlines())
            elif 400 <= reply.status < 500 and reply.status not in (401, 403, 429):
                rules.allow_all = True  # no robots.txt: no rules (RFC 9309)
            else:
                rules.disallow_all = True
            self._robots = rules
        return self._robots.can_fetch(USER_AGENT, url)

    def _refuse(self, reason: str) -> KapRefused:
        """Ends the session: every later request raises the same refusal."""
        self._refused = KapRefused(reason)
        return self._refused

    def _same_host(self, url: str, location: str) -> str:
        target = urllib.parse.urljoin(url, location)
        if not target.startswith(f"{BASE_URL}/"):
            raise self._refuse(f"{url} redirects to another host: {target}")
        return target

    def _fetch(self, url: str, *, page: bool = False) -> bytes:
        """The body of a GET. page: a web page is what we asked for, not a refusal."""
        for _ in range(MAX_REDIRECTS + 1):
            if not self._allowed(url):
                raise self._refuse(f"robots.txt disallows {url}")
            reply = self._request(url)
            if 300 <= reply.status < 400 and reply.location:
                url = self._same_host(url, reply.location)
                continue
            if reply.status == 404:
                raise KapError(f"not on KAP: {url}")
            if reply.status != 200:
                raise self._refuse(f"KAP refused {url} (HTTP {reply.status}); not retrying")
            if len(reply.body) > MAX_PDF_BYTES:
                raise KapError(f"{url} is larger than {MAX_PDF_BYTES} bytes")
            if not page and _is_web_page(reply.body):
                raise self._refuse(f"KAP answered {url} with a web page; not retrying")
            return reply.body
        raise KapError(f"too many redirects for {url}")

    def _json(self, url: str) -> list:
        body = self._fetch(url)
        try:
            data = json.loads(body)
        except ValueError:
            raise KapError(f"expected JSON from {url}, got {body[:60]!r}") from None
        if not isinstance(data, list):
            raise KapError(f"expected a list from {url}, got {type(data).__name__}")
        return data

    # --- discovery -----------------------------------------------------------------------------

    def directory(self) -> dict[str, str]:
        """KAP fund code -> KAP fund id, for every fund on KAP. Cached on disk for a week."""
        if self._directory is None:
            self._directory = self._cached_directory() or self._fetch_directory()
        return self._directory

    def known_codes(self) -> frozenset[str]:
        """Every fund code KAP knows, with the few its list misses.

        From a list at most a day old: a fund that is newer than the list would look invented.
        """
        if self.directory() and self._stale:
            self._directory = self._fetch_directory()
        return frozenset(self.directory()) | frozenset(EXTRA_FUND_IDS)

    def _fund_id(self, fund_code: str) -> str | None:
        """From the list; a miss in a list older than a day is looked up in a fresh one, once."""
        fund_id = self.directory().get(fund_code)
        if fund_id is None and self._stale:
            self._directory = self._fetch_directory()
            fund_id = self._directory.get(fund_code)
        return fund_id

    def _cache_file(self) -> Path | None:
        return self.cache_dir / "fund_directory.json" if self.cache_dir else None

    def _cached_directory(self) -> dict[str, str] | None:
        path = self._cache_file()
        if path is None or not path.is_file():
            return None
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            age = datetime.now(UTC) - datetime.fromisoformat(record["fetched_at"])
            self._stale = age > timedelta(days=1)
            return dict(record["funds"]) if age < DIRECTORY_MAX_AGE else None
        except (ValueError, KeyError, TypeError):
            return None  # damaged cache: fetch it again

    def _fetch_directory(self) -> dict[str, str]:
        html = self._fetch(f"{BASE_URL}/tr/YatirimFonlari/ALL", page=True).decode(
            "utf-8", "replace"
        )
        funds = parse_directory(html)
        self._stale = False
        if path := self._cache_file():
            path.parent.mkdir(parents=True, exist_ok=True)
            record = {"fetched_at": datetime.now(UTC).isoformat(), "funds": funds}
            # Written aside, then moved: an interrupted or parallel write never leaves half a file.
            with tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", dir=path.parent, suffix=".tmp", delete=False
            ) as partial:
                json.dump(record, partial, ensure_ascii=False)
            Path(partial.name).replace(path)
        return funds

    def reports(self, fund_code: str, days: int = 365) -> list[KapReport]:
        """The fund's portfolio reports of the last `days` days, newest first."""
        # The listing is asked for by id, so a known id doesn't need the 7 MB fund list.
        fund_id = EXTRA_FUND_IDS.get(fund_code) or self._fund_id(fund_code)
        if fund_id is None:
            raise KapError(f"KAP lists no fund with the code {fund_code}")
        rows = self._json(
            f"{BASE_URL}/tr/api/disclosure/filter/FILTERYFBF/{fund_id}/{PORTFOLIO_REPORT}/{days}"
        )
        try:
            found = [r for x in rows if (r := parse_report_row(fund_code, x["disclosureBasic"]))]
        except (KeyError, TypeError, ValueError) as exc:
            raise KapError(f"KAP's report list changed format: {exc!r}") from None
        return sorted(found, key=lambda r: r.published_at, reverse=True)

    def attachment(self, report: KapReport) -> Attachment:
        return choose_attachment(report, self.attachments(report))

    def attachments(self, report: KapReport) -> list[Attachment]:
        """Every PDF attached to the disclosure."""
        detail = self._json(
            f"{BASE_URL}/tr/api/notification/attachment-detail/{report.disclosure_index}"
        )
        try:
            files = [f for d in detail for f in d.get("attachments") or []]
            return [
                Attachment(f["objId"], f["fileName"])
                for f in files
                if f["fileExtension"].lower() == "pdf"
            ]
        except (KeyError, TypeError, AttributeError) as exc:
            raise KapError(f"KAP's attachment list changed format: {exc!r}") from None

    def download(self, attachment: Attachment) -> bytes:
        return self._fetch(attachment.url)


def _is_web_page(body: bytes) -> bool:
    return (
        body[:200]
        .removeprefix(b"\xef\xbb\xbf")
        .lstrip()
        .lower()
        .startswith((b"<html", b"<!doctype"))
    )


def choose_attachment(report: KapReport, pdfs: list[Attachment]) -> Attachment:
    """The report among a disclosure's PDFs.

    Some funds attach a second file (IRB_2026.09A.pdf, "DLY_2026.09 FTD.pdf"). The report itself
    carries KAP's usual name, <CODE>_<year>.<month>.pdf, with the month of its period. If that
    doesn't single one out, a person has to look: it is an error, not a guess.
    """
    if len(pdfs) > 1:
        months = (report.period_start, report.period_end)  # a week can touch two months
        usual = {f"{report.fund_code}_{d:%Y.%m}.pdf".lower() for d in months}
        named = [a for a in pdfs if a.file_name.lower() in usual]
        if len(named) == 1:
            ignored = tuple(a.file_name for a in pdfs if a is not named[0])
            return Attachment(named[0].file_id, named[0].file_name, ignored)
    if len(pdfs) != 1:
        names = ", ".join(a.file_name for a in pdfs) or "none"
        raise KapError(f"{report.url}: can't tell which PDF is the report ({names})")
    return pdfs[0]


def parse_directory(html: str) -> dict[str, str]:
    """Fund code -> fund id from the JSON that the fund list page embeds (escaped, in a script)."""
    # The page embeds the list twice over, as JSON inside a JavaScript string.
    text = html.replace('\\"', '"').replace("\\\\", "\\")
    funds: dict[str, str] = {}
    blocks = re.findall(r'\{[^{}]*"fundCode"[^{}]*\}', text)
    # An entry we can't read means a list with holes: better no list than a wrong "not on KAP" for a
    # week. Entries without an id are companies; codes like ".." are KAP's own test funds.
    broken = KapError("KAP's fund list page changed format: some funds can't be read")
    if len(blocks) != text.count('"fundCode"'):
        raise broken
    for block in blocks:
        try:
            entry = json.loads(block)
            code, fund_id = entry["fundCode"], entry["fundOid"]
        except (ValueError, KeyError):
            raise broken from None
        if fund_id is None or not code or not re.fullmatch(r"[A-Z0-9]+", code):
            continue
        if not re.fullmatch(r"[0-9A-Fa-f]{32}", fund_id):
            raise broken
        if funds.setdefault(code, fund_id) != fund_id:
            raise KapError(f"KAP's fund list has two funds with the code {code}")
    if not funds:
        raise KapError("no funds in KAP's fund list page: its format changed")
    return funds


# disclosureBasic.isChanged: the corrected report stays listed next to the one that replaces it.
_REVISIONS = {
    None: Revision.ORIGINAL,
    "DUZELTILEN": Revision.SUPERSEDED,
    "DUZENLENEN": Revision.CORRECTION,
}


def parse_report_row(fund_code: str, row: dict) -> KapReport | None:
    """A listing row, or None when its period can't be trusted (it is then not used at all).

    The publication date catches a period that is weeks off, not one that is a week off.
    """
    published = datetime.strptime(row["publishDate"], "%d.%m.%Y %H:%M:%S").replace(tzinfo=ISTANBUL)
    if row.get("isChanged") not in _REVISIONS:
        return None
    period = declared_period(row["year"], row["donem"], row["period"])
    # The period is over when it is reported, and reported soon after.
    if period is None or not period[1] <= published.date() <= period[1] + timedelta(days=62):
        return None
    start, end, kind = period
    # A report KAP blocked is withdrawn: like a corrected one, kept but never used.
    revision = Revision.SUPERSEDED if row.get("isBlocked") else _REVISIONS[row.get("isChanged")]
    name = row.get("companyTitle") or ""
    return KapReport(fund_code, row["disclosureIndex"], published, start, end, kind, revision, name)


def declared_period(year: int, number: int, unit: str) -> tuple[date, date, ReportKind] | None:
    """KAP's (year, number, unit) as dates: AB = month, HB = week, Monday to Friday.

    Weeks are counted from the year's first Monday, not as ISO weeks: AP7's week 39 of 2026 is
    28.09-02.10. Checked on the weekly reports of data/corpus.csv (tests/research/test_kap.py).
    Some funds print the week to Sunday (NLK, 04.10); KAP's number is the same.
    """
    if unit == "AB" and 1 <= number <= 12:
        start = date(year, number, 1)
        end = (start + timedelta(days=32)).replace(day=1) - timedelta(days=1)
        return start, end, ReportKind.MONTHLY
    if unit == "HB" and 1 <= number <= 53:
        january = date(year, 1, 1)
        first_monday = january + timedelta(days=-january.weekday() % 7)
        start = first_monday + timedelta(weeks=number - 1)
        if start.year != year:
            return None  # week 53 of a year with 52: we don't know what KAP means by it
        return start, start + timedelta(days=4), ReportKind.WEEKLY
    return None


def choose_report(reports: list[KapReport], reference: date | None) -> KapReport | None:
    """The report to use for a reference date (decision 0004), never a superseded one.

    reference None (the root fund): the newest period. Otherwise the period ending closest to it,
    the later one on a tie. Two reports of one period: the last published. None if even the
    closest one ends more than MAX_GAP_DAYS away.
    """
    usable = [r for r in reports if r.revision is not Revision.SUPERSEDED]
    if not usable:
        return None
    if reference is None:
        return max(usable, key=lambda r: (r.period_end, r.published_at))
    closest = min(
        usable,
        key=lambda r: (
            abs((r.period_end - reference).days),
            -r.period_end.toordinal(),
            -r.published_at.timestamp(),
        ),
    )
    gap = abs((closest.period_end - reference).days)
    return closest if gap <= MAX_GAP_DAYS else None
