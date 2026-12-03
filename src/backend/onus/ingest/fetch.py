"""Live-mode PDF fetchers for arXiv and OpenReview (PDF only). (Phase 2)

Only the PDF is ever fetched for analysis: never OpenReview reviews or decisions (those would be labels).
`fetch_title` reads the display title from the source's metadata (the arXiv API, or the OpenReview submission
note's `title` field only; every other field is discarded unread). The title is only shown in the app; it is
never a pipeline input. Tests mock HTTP with `httpx.MockTransport`; nothing in the test suite touches the
network.

OpenReview (since late 2026) answers anonymous PDF and API requests with a Cloudflare Turnstile human check
(403 `ChallengeRequiredError`). Onus does not try to pass that check. If `OPENREVIEW_USERNAME` and
`OPENREVIEW_PASSWORD` are set, it signs in to the OpenReview API (its documented `/login`) and downloads with the
bearer token; otherwise a challenged download fails with a message asking the user to upload the PDF.
"""

from __future__ import annotations

import hashlib
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path

import httpx

ARXIV_PDF = "https://arxiv.org/pdf/{id}"
OPENREVIEW_PDF = "https://openreview.net/pdf?id={id}"
ARXIV_META = "https://export.arxiv.org/api/query?id_list={id}"
OPENREVIEW_META = "https://api2.openreview.net/notes?id={id}"
OPENREVIEW_API_PDF = "https://api2.openreview.net/pdf?id={id}"
OPENREVIEW_LOGIN = "https://api2.openreview.net/login"
OPENREVIEW_CHALLENGE = ("OpenReview now asks for a human check before automated downloads; please download the PDF "
                        "from OpenReview and upload it here")
_TOKEN_TTL_S = 6 * 3600
_token_cache: dict[str, tuple[str, float]] = {}
_FROM_SETTINGS = object()

_ARXIV_ID = re.compile(r"^(?:\d{4}\.\d{4,5}|[a-z\-]+(?:\.[A-Z]{2})?/\d{7})(?:v\d+)?$", re.IGNORECASE)
_OPENREVIEW_ID = re.compile(r"^[A-Za-z0-9_\-]{6,20}$")


class FetchError(RuntimeError):
    pass


@dataclass
class PaperRef:
    source: str  # arxiv | openreview
    external_id: str

    @property
    def paper_id(self) -> str:
        return f"{self.source}:{self.external_id}"

    @property
    def pdf_url(self) -> str:
        return (ARXIV_PDF if self.source == "arxiv" else OPENREVIEW_PDF).format(id=self.external_id)


def parse_ref(s: str) -> PaperRef:
    """Accepts "arxiv:2401.01234", "2401.01234v2", arXiv abs/pdf/html URLs, arXiv DOIs (10.48550/arXiv.<id>,
    bare or as a doi.org URL), "openreview:<id>", OpenReview forum/pdf URLs. Raises ValueError on anything else."""
    s = s.strip()
    m = re.match(r"^(?:https?://)?(?:www\.|export\.)?arxiv\.org/(?:abs|pdf|html)/(?P<id>[^?#\s]+?)(?:\.pdf)?/?(?:[?#]\S*)?$",
                 s, re.IGNORECASE)
    if m:
        s = "arxiv:" + m.group("id")
    m = re.match(r"^(?:(?:https?://)?(?:dx\.)?doi\.org/|doi:\s*)?10\.48550/arxiv\.(?P<id>\S+?)/?$", s, re.IGNORECASE)
    if m:
        s = "arxiv:" + m.group("id")
    m = re.match(r"^https?://(?:www\.)?openreview\.net/(?:forum|pdf)\?(?:.*&)?id=(?P<id>[A-Za-z0-9_\-]+)", s, re.IGNORECASE)
    if m:
        s = "openreview:" + m.group("id")
    if s.lower().startswith("arxiv:"):
        ident = s.split(":", 1)[1]
        if _ARXIV_ID.match(ident):
            return PaperRef("arxiv", ident)
        raise ValueError(f"not an arXiv id: {ident!r}")
    if s.lower().startswith("openreview:"):
        ident = s.split(":", 1)[1]
        if _OPENREVIEW_ID.match(ident):
            return PaperRef("openreview", ident)
        raise ValueError(f"not an OpenReview id: {ident!r}")
    if _ARXIV_ID.match(s):
        return PaperRef("arxiv", s)
    raise ValueError(f"unrecognised paper reference: {s!r}")


def _openreview_credentials() -> tuple[str, str] | None:
    """OPENREVIEW_USERNAME / OPENREVIEW_PASSWORD from the environment (a Railway secret in production). Read here,
    not in config.Settings, because config.py is part of the frozen pipeline fingerprint and this file is not."""
    user, password = os.environ.get("OPENREVIEW_USERNAME", ""), os.environ.get("OPENREVIEW_PASSWORD", "")
    return (user, password) if user and password else None


def openreview_token(client: httpx.Client, credentials: tuple[str, str] | None) -> str | None:
    """A bearer token from the OpenReview API's /login, cached for a few hours; None without credentials.
    Error messages never include the credentials."""
    if not credentials:
        return None
    cached = _token_cache.get(credentials[0])
    if cached and time.time() - cached[1] < _TOKEN_TTL_S:
        return cached[0]
    try:
        r = client.post(OPENREVIEW_LOGIN, json={"id": credentials[0], "password": credentials[1]})
    except httpx.HTTPError as e:
        raise FetchError(f"OpenReview sign-in failed ({type(e).__name__})") from e
    token = None
    if r.status_code == 200:
        try:
            token = (r.json() or {}).get("token")
        except ValueError:
            token = None
    if not isinstance(token, str) or not token:
        raise FetchError(f"OpenReview sign-in failed (HTTP {r.status_code})")
    _token_cache[credentials[0]] = (token, time.time())
    return token


def _is_challenge(r: httpx.Response) -> bool:
    try:
        body = r.read()[:20000].decode("utf-8", "replace")
    except httpx.HTTPError:
        return False
    return "ChallengeRequired" in body or "/challenge" in body or "turnstile" in body.lower()


def fetch_pdf(ref: PaperRef, *, max_mb: float = 20, client: httpx.Client | None = None,
              timeout: float = 60.0, credentials: object = _FROM_SETTINGS) -> bytes:
    """Download the PDF for `ref`. Validates the %PDF magic and the size cap. OpenReview: signs in first when
    credentials are configured (see the module docstring)."""
    own = client is None
    client = client or httpx.Client(timeout=timeout, follow_redirects=True,
                                    headers={"User-Agent": "onus-pdf-fetch/0.1"})
    limit = int(max_mb * 1024 * 1024)
    url, headers = ref.pdf_url, {}
    try:
        if ref.source == "openreview":
            creds = _openreview_credentials() if credentials is _FROM_SETTINGS else credentials
            token = openreview_token(client, creds)  # type: ignore[arg-type]
            if token:
                url, headers = OPENREVIEW_API_PDF.format(id=ref.external_id), {"Authorization": f"Bearer {token}"}
        with client.stream("GET", url, headers=headers) as r:
            if r.status_code == 403 and ref.source == "openreview" and _is_challenge(r):
                raise FetchError(f"{ref.paper_id}: {OPENREVIEW_CHALLENGE}")
            if r.status_code != 200:
                raise FetchError(f"{ref.paper_id}: HTTP {r.status_code}")
            declared = int(r.headers.get("content-length") or 0)
            if declared > limit:
                raise FetchError(f"{ref.paper_id}: PDF larger than {max_mb} MB")
            buf = bytearray()
            for chunk in r.iter_bytes():
                buf += chunk
                if len(buf) > limit:
                    raise FetchError(f"{ref.paper_id}: PDF larger than {max_mb} MB")
    except httpx.HTTPError as e:
        raise FetchError(f"{ref.paper_id}: {type(e).__name__}") from e
    finally:
        if own:
            client.close()
    data = bytes(buf)
    if not data.startswith(b"%PDF"):
        raise FetchError(f"{ref.paper_id}: response is not a PDF")
    return data


def _clean_title(t: object) -> str | None:
    if not isinstance(t, str):
        return None
    t = " ".join(t.split())
    return t[:500] if t else None


def fetch_title(ref: PaperRef, *, client: httpx.Client | None = None, timeout: float = 15.0,
                credentials: object = _FROM_SETTINGS) -> str | None:
    """The paper's title from the source's metadata, or None (any error: the caller falls back to the parsed
    title). arXiv: the Atom feed's entry title. OpenReview: `content.title` of the submission note."""
    own = client is None
    client = client or httpx.Client(timeout=timeout, follow_redirects=True,
                                    headers={"User-Agent": "onus-pdf-fetch/0.1"})
    try:
        if ref.source == "arxiv":
            import xml.etree.ElementTree as ET

            r = client.get(ARXIV_META.format(id=ref.external_id))
            if r.status_code != 200 or len(r.content) > 2_000_000:
                return None
            ns = {"a": "http://www.w3.org/2005/Atom"}
            entry = ET.fromstring(r.content).find("a:entry", ns)
            title = entry.find("a:title", ns) if entry is not None else None
            t = _clean_title(title.text if title is not None else None)
            return None if t in (None, "Error") else t
        if ref.source == "openreview":
            creds = _openreview_credentials() if credentials is _FROM_SETTINGS else credentials
            try:
                token = openreview_token(client, creds)  # type: ignore[arg-type]
            except FetchError:
                return None
            headers = {"Authorization": f"Bearer {token}"} if token else {}
            r = client.get(OPENREVIEW_META.format(id=ref.external_id), headers=headers)
            if r.status_code != 200 or len(r.content) > 2_000_000:
                return None
            notes = (r.json() or {}).get("notes") or []
            if not notes or not isinstance(notes[0], dict):
                return None
            title = (notes[0].get("content") or {}).get("title")
            return _clean_title(title.get("value") if isinstance(title, dict) else title)
    except (httpx.HTTPError, ValueError, AttributeError, SyntaxError):  # SyntaxError: XML ParseError
        return None
    finally:
        if own:
            client.close()
    return None


def store_upload(data: bytes, var_dir: Path) -> tuple[Path, str]:
    """Save PDF bytes as `$ONUS_VAR_DIR/uploads/<sha256>.pdf`; returns (path, sha256)."""
    if not data.startswith(b"%PDF"):
        raise FetchError("not a PDF")
    sha = hashlib.sha256(data).hexdigest()
    d = var_dir / "uploads"
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{sha}.pdf"
    if not p.exists():
        tmp = p.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(p)
    return p, sha
