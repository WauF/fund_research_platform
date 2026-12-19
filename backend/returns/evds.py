"""Client for the web service of EVDS, the TCMB's statistics site (decision 0016).

Follows the "EVDS Web Servis Kılavuzu": the key goes in a header, dates are dd-mm-yyyy, one request
returns at most 1000 observations, and data should be fetched at most once a day. Only
`scripts.fetch_returns` uses it.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from datetime import date, datetime
from math import isfinite

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_URL = "https://evds3.tcmb.gov.tr/igmevdsms-dis"
USER_AGENT = "academic-fund-research/1.0 (low volume)"
MAX_DAYS = 1000  # more than this and EVDS silently drops the oldest days
SERIES_PER_REQUEST = 20
DELAY = 1.0  # seconds between two requests
TIMEOUT = 60.0


class EvdsError(Exception):
    """EVDS refused the request, or answered something we can't use."""


class _Settings(BaseSettings):
    """MARKET_DATA_API_KEY from the environment, else from .env (run from backend/)."""

    model_config = SettingsConfigDict(env_file="../.env", extra="ignore")

    market_data_api_key: str = ""


def api_key() -> str:
    key = _Settings().market_data_api_key.strip()
    if not key:
        raise EvdsError(
            "MARKET_DATA_API_KEY is empty; put your EVDS key in .env (see .env.example)"
        )
    if not key.isprintable():  # http.client would put the whole header in its error
        raise EvdsError("MARKET_DATA_API_KEY contains a line break or another control character")
    return key


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs) -> None:
        return None  # the key must not follow a redirect to another host


_OPENER = urllib.request.build_opener(_NoRedirect)


def _get(path: str, key: str) -> bytes:
    request = urllib.request.Request(
        f"{BASE_URL}/{path}", headers={"key": key, "User-Agent": USER_AGENT}
    )
    try:
        with _OPENER.open(request, timeout=TIMEOUT) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        hint = "; is the key right?" if exc.code == 403 else ""
        raise EvdsError(f"EVDS answered HTTP {exc.code}{hint}") from None
    except OSError as exc:  # URLError and timeouts
        raise EvdsError(f"EVDS can't be reached: {exc}") from None


type Observations = dict[date, float]


class EvdsClient:
    def __init__(
        self,
        key: str,
        get: Callable[[str, str], bytes] = _get,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._key = key
        self._get = get
        self._sleep = sleep
        self.requests = 0

    def _json(self, path: str):
        if self.requests:
            self._sleep(DELAY)
        self.requests += 1
        body = self._get(path, self._key)
        try:
            return json.loads(body)
        except ValueError:
            raise EvdsError("EVDS answered with something that isn't JSON") from None

    def names(self, group: str) -> dict[str, str]:
        """Series code -> name, for every series of a data group."""
        rows = self._json(f"serieList/type=json&code={group}")
        try:
            names = {row["SERIE_CODE"]: " ".join(row["SERIE_NAME"].split()) for row in rows}
        except (TypeError, KeyError, AttributeError):
            raise EvdsError(f"unexpected series list for {group}") from None
        if not names or len(names) != len(rows):
            raise EvdsError(f"no series in {group}, or one listed twice")
        return names

    def observations(self, codes: Sequence[str], start: date, end: date) -> dict[str, Observations]:
        """Code -> {date: value}. Days without a value are left out."""
        if not 0 <= (end - start).days < MAX_DAYS:
            raise ValueError(f"ask for 1 to {MAX_DAYS} days at a time")
        found: dict[str, Observations] = {}
        for i in range(0, len(codes), SERIES_PER_REQUEST):
            found |= self._batch(codes[i : i + SERIES_PER_REQUEST], start, end)
        return found

    def _batch(self, codes: Sequence[str], start: date, end: date) -> dict[str, Observations]:
        answer = self._json(
            f"series={'-'.join(codes)}&startDate={start:%d-%m-%Y}&endDate={end:%d-%m-%Y}&type=json"
        )
        try:
            items = answer["items"]
            total = int(answer.get("totalCount", len(items)))
        except (TypeError, KeyError, ValueError, AttributeError):
            raise EvdsError("unexpected answer: no list of observations") from None
        if total != len(items):
            raise EvdsError(f"EVDS sent {len(items)} of {total} days")
        fields = {code: code.replace(".", "_") for code in codes}
        seen: set[date] = set()
        found: dict[str, Observations] = {code: {} for code in codes}
        for item in items:
            try:
                day = datetime.strptime(item["Tarih"], "%d-%m-%Y").date()
                row = {code: item[field] for code, field in fields.items()}
                numbers = {c: _number(v) for c, v in row.items() if v not in (None, "")}
            except (TypeError, KeyError, ValueError):
                raise EvdsError(f"unreadable observation: {str(item)[:200]}") from None
            if day in seen or not start <= day <= end:
                raise EvdsError(f"EVDS sent {day} twice, or it wasn't asked for")
            seen.add(day)
            for code, number in numbers.items():
                found[code][day] = number
        return found


def _number(text: str | float) -> float:
    if isinstance(text, bool):
        raise ValueError("not a number")
    value = float(text)
    if not isfinite(value):
        raise ValueError("not a finite number")
    return value
