#!/usr/bin/env python3
"""Fetch a source page as text, falling back to fair copies when the site blocks scripts.

Usage:
  .venv/bin/python -I scripts/fetch_source.py <videoId> <url> [--name NAME] [--find REGEX ...] [--max N] [--links] [--refresh]

Routes, in order (it stops at the first one that returns real text):
  1. a direct fetch (a page counts as blocked on HTTP 401/403/429/503, a bot-wall page, or a redirect to one);
  2. a known script-friendly copy of the same document:
     Google Docs -> /export?format=txt · federalregister.gov -> govinfo.gov ·
     PMC / PubMed / Europe PMC / a DOI -> the Europe PMC REST API (full text if open access, else the abstract);
  3. the Wayback Machine's closest snapshot (archive.org availability API).
It never tries to defeat a bot wall: no CAPTCHA solving, proxies or faked browser fingerprints.
Like a browser, it keeps session cookies for the run: a document link that bounces to its landing page
(e.g. dLib) is asked for once more with that page's cookie. Non-ASCII URLs are percent-encoded.
If every route fails, open the page in a browser (see AGENTS.md, Browser fallback).

Writes cache/<videoId>/src/<name>.txt with a header that says which copy was read and which URL to cite
(PDFs are also kept as .pdf; Word .docx files are read as text). A cached file is reused unless --refresh is given, so --find can be re-run
without fetching again; if the name is taken by another URL, a short hash is added to it.
--find prints the first 5 matches (--max N for more) with context, using Python re (case-insensitive).
A slow site can't hold it up: each request is abandoned after 60 s, and all routes together after 105 s
(a PDF that arrives at the last moment still gets 10 s to be converted).
For HTML pages the outbound links (in page order, with their text) go to <name>.links.txt: a footnoted
script or citations page keeps its source URLs there. --links prints that file.
"""
import codecs
import gzip
import hashlib
import http.client
import http.cookiejar
import html
import io
import json
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UA = "Mozilla/5.0 (compatible; fact-check source fetcher)"
TIMEOUT = 30  # seconds without any data
REQUEST_LIMIT = 60  # seconds for one request, from name lookup to last byte
RUN_LIMIT = 105  # seconds for all routes together: below the 2-minute limit many agents put on a command
DEADLINE = float("inf")  # set by main()
PDF_MIN = 10  # seconds a PDF conversion always gets, even when RUN_LIMIT is nearly used up
MAX_BYTES = 30 * 1024 * 1024
MIN_TEXT = 800  # an HTML page with less readable text than this is treated as a shell, not an article
BOT_WALL = re.compile(
    r"_Incapsula_Resource|Incapsula incident|cf-chl|challenge-platform|Just a moment\.\.\.|Attention Required! \| Cloudflare"
    r"|g-recaptcha|recaptcha/api|Please enable JS and disable any ad blocker|Request unsuccessful\. Incapsula"
    r"|Access Denied</title>|captcha-delivery|px-captcha|Pardon Our Interruption", re.I)
# Interstitials that say so in their visible text, and are too long for the MIN_TEXT test (e.g. ctext.org)
WALL_TEXT = re.compile(r"Checking the security of your connection|Checking your browser before accessing"
                       r"|Verify(?:ing)? (?:that )?you are (?:a )?human", re.I)
WALL_MAX = 3000  # a longer page that merely quotes such a phrase is a real article
# Text a page shows until its scripts load the article. Long pages can hold such a line next to the full text.
LOADING_TEXT = re.compile(r"\bloading (?:content|article|page|story)\b|\bplease (?:enable|turn on) javascript\b", re.I)
BOT_HOST = re.compile(r"unblock|captcha|challenge|are-you-human|validate\.perfdrive", re.I)


PDF_LINKS: list = []  # PDF links on the last HTML page decoded (shown when the page is short)
PAGE_LINKS: list = []  # (text, url) outbound links on the last HTML page decoded, in page order


def page_links(page: str, base: str) -> list:
    page = re.sub(r"(?is)<(script|style|noscript|svg|nav|footer|header)\b.*?</\1>", " ", page)
    wayback_ = re.compile(r"^https?://web\.archive\.org/web/\d+(?:[a-z]{2}_)?/")
    base = wayback_.sub("", base)  # resolve relative links against the archived page's own address
    seen, out = set(), []
    for href, inner in re.findall(r'(?is)<a\b[^>]*?href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', page):
        url = wayback_.sub("", urllib.parse.urljoin(base, html.unescape(href.strip())))
        url = re.sub(r"([?&])(?:ref|utm_\w+)=[^&#]*&?", r"\1", url).rstrip("?&")  # drop tracking tags
        if not url.startswith("http") or url.split("#")[0] == base.split("#")[0] or url in seen:
            continue
        seen.add(url)
        out.append((re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", inner))).strip()[:120], url))
    return out


class Blocked(Exception):
    pass


# Session cookies are kept for the run, as a browser does: some document servers (e.g. dLib) send a PDF link
# to its landing page until that page has set a session cookie.
OPENER = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
DOC_URL = re.compile(r"\.pdf(?:$|[?#])|/pdf/?(?:$|[?#])|/stream/|/download\b|/bitstream/", re.I)
DOC_LINK = re.compile(DOC_URL.pattern + r"|\.docx?(?:$|[?#])|/doi/e?pdf/|/pdf/\d|/viewcontent\.cgi", re.I)  # more forms, for links on a page
ARTICLE_META = re.compile(rb"<meta\b[^<>]*citation_(?:title|pdf_url)\b", re.I)  # the page describes one paper, for search engines


def iri_to_uri(url: str) -> str:
    """Percent-encode non-ASCII characters (urllib refuses them); keep existing %-escapes and the host."""
    p = urllib.parse.urlsplit(url)
    host = p.hostname.encode("idna").decode() if p.hostname and not p.hostname.isascii() else p.netloc
    if p.hostname and not p.hostname.isascii() and p.port:
        host += f":{p.port}"
    safe = "/:@!$&'()*+,;=%~-._"
    return urllib.parse.urlunsplit((p.scheme, host, urllib.parse.quote(p.path, safe=safe),
                                    urllib.parse.quote(p.query, safe=safe + "?"), urllib.parse.quote(p.fragment, safe=safe)))


def http_get(url: str, accept: str = "*/*", referer: str = ""):
    """Return (final_url, content_type, bytes). Raises Blocked or OSError.

    The request runs in a thread, so the time limit covers all of it: name lookup, connecting, headers, redirects and
    body. A socket timeout alone never ends a site that keeps sending a few bytes. An abandoned thread ends with the script.
    """
    limit = min(REQUEST_LIMIT, DEADLINE - time.monotonic())
    if limit <= 0:
        raise OSError("time limit reached")
    result, error = [], []

    def work():
        try:
            result.append(request(url, accept, referer))
        except BaseException as e:  # handed to the caller below
            error.append(e)

    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    worker.join(limit)
    if error:
        raise error[0]
    if not result:
        raise OSError(f"time limit reached after {limit:.0f} s")
    return result[0]


PACKED = re.compile(r"\b(?:gzip|br|zstd|deflate|compress)\b", re.I)  # other values ("utf-8", "none") are mistakes: nothing is packed


def unpack(raw: bytes, encoding: str) -> bytes:
    """Undo the compression a server used. Some use one we didn't ask for: the Wayback Machine passes on zstd or
    Brotli when the original site did. Raises OSError if it can't, so that packed bytes are never saved as text."""
    kind = encoding.strip().lower()
    if kind in ("gzip", "x-gzip"):
        return gzip.decompress(raw)
    try:
        if kind == "br":
            import brotli
            return brotli.decompress(raw)
        if kind == "zstd":
            import zstandard
            out = b""
            while raw:  # one frame at a time
                frame = zstandard.ZstdDecompressor().decompressobj()
                out += frame.decompress(raw)
                if not frame.eof:
                    raise OSError("download cut off (zstd)")
                raw = frame.unused_data
            return out
    except ImportError as e:
        raise OSError(f"compressed with {kind}, and the Python package {e.name} is missing: run scripts/setup.sh") from None
    except (brotli.error if kind == "br" else zstandard.ZstdError) as e:
        raise OSError(f"broken {kind} data ({e})") from None
    raise OSError(f"compressed in a way this script can't undo ({kind})")


def request(url: str, accept: str, referer: str):
    """One request without an overall time limit: call http_get instead."""
    url = iri_to_uri(url)
    headers = {"User-Agent": UA, "Accept": accept, "Accept-Encoding": "gzip"}
    if referer:
        headers["Referer"] = referer
    req = urllib.request.Request(url, headers=headers)
    try:
        with OPENER.open(req, timeout=TIMEOUT) as r:
            raw = r.read(MAX_BYTES)
            if PACKED.search(packing := r.headers.get("Content-Encoding", "")):
                raw = unpack(raw, packing)  # fails by itself if cut off; some sites state the unpacked size as the length
            elif r.length and len(raw) < MAX_BYTES:  # bytes still owed: half a page must not pass for the whole one
                raise OSError(f"download cut off after {len(raw)} bytes")
            final, ctype = r.geturl(), r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 429, 503):
            raise Blocked(f"HTTP {e.code}") from None
        raise OSError(f"HTTP {e.code}") from None
    except urllib.error.URLError as e:
        raise OSError(str(e.reason)) from None
    except (http.client.HTTPException, EOFError, zlib.error) as e:  # a broken or cut-off response
        raise OSError(f"broken response ({type(e).__name__})") from None
    if urllib.parse.urlparse(final).netloc != urllib.parse.urlparse(url).netloc and BOT_HOST.search(final):
        raise Blocked(f"redirected to a bot gate: {final}")
    return final, ctype, raw


def html_to_text(page: str) -> str:
    page = re.sub(r"(?is)<(script|style|noscript|svg|nav|footer|header)\b.*?</\1>", " ", page)
    page = re.sub(r"(?i)<br\s*/?>|</(p|div|li|tr|h[1-6]|blockquote|section|article)>", "\n", page)
    text = html.unescape(re.sub(r"<[^>]+>", " ", page))
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


def xml_to_text(xml: str) -> str:
    xml = re.sub(r"(?i)</(p|title|sec|abstract|caption|td|tr|label)>", "\n", xml)
    text = html.unescape(re.sub(r"<[^>]+>", " ", xml))
    return re.sub(r"\n\s*\n+", "\n\n", re.sub(r"[ \t]+", " ", text)).strip()


def pdf_to_text(raw: bytes, pdf_path: Path) -> str:
    pdf_path.write_bytes(raw)
    if not shutil.which("pdftotext"):
        return "[PDF saved; pdftotext (poppler-utils) is not installed, so no text was extracted]"
    try:
        out = subprocess.run(["pdftotext", "-layout", str(pdf_path), "-"], capture_output=True, text=True,
                             timeout=min(RUN_LIMIT, max(PDF_MIN, DEADLINE - time.monotonic())))
    except subprocess.TimeoutExpired:
        raise OSError(f"converting the PDF took too long; it is saved as {pdf_path}") from None
    text = out.stdout.strip()
    if len(re.findall(r"[^\W\d_]", text)) < 500:  # letters, not page breaks or stray numbers
        return ("[Scanned PDF with no text layer. Render the pages you need and view the images:\n"
                f" pdftoppm -r 110 -gray -f N -l M -png '{pdf_path}' '{pdf_path.with_suffix('')}-p']")
    return text


def docx_to_text(raw: bytes):
    """Text of a Word .docx (tables included), or None if this zip isn't one."""
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            if "word/document.xml" not in z.namelist():
                return None
            xml = z.read("word/document.xml").decode("utf-8", "replace")
    except zipfile.BadZipFile:
        return None
    xml = re.sub(r"</w:p>|<w:br\b[^>]*>", "\n", xml)
    xml = re.sub(r"</w:tc>|<w:tab\b[^>]*>", " ", xml)
    text = html.unescape(re.sub(r"<[^>]+>", "", xml))  # no space: Word splits words across runs
    return re.sub(r"\n\s*\n+", "\n\n", re.sub(r"[ \t]+", " ", text)).strip()


def to_text(raw: bytes, ctype: str) -> str:
    """Decode a page: UTF-8 if it is valid, else the character set it declares. Raises OSError if the result is garbage."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        pass
    declared = re.search(r"charset=[\"']?([\w-]+)", ctype + " " + raw[:4096].decode("latin-1"), re.I)
    try:
        charset = codecs.lookup(declared.group(1) if declared else "utf-8").name
        if charset in ("iso8859-1", "ascii"):  # under any spelling
            charset = "cp1252"  # as browsers do: pages with this label use its dashes and quotes, which Latin-1 makes invisible
        body = raw.decode(charset, "replace")
    except LookupError:
        body = raw.decode("utf-8", "replace")
    if body.count("\ufffd") > len(body) / 10:
        raise OSError("not readable as text (binary data, or an undeclared character set)")
    return body


def decode(final: str, ctype: str, raw: bytes, pdf_path: Path) -> str:
    PDF_LINKS.clear()
    PAGE_LINKS.clear()
    if "pdf" in ctype or raw[:5] == b"%PDF-":
        return pdf_to_text(raw, pdf_path)
    if raw[:4] == b"PK\x03\x04":  # a zip: Word files are readable, anything else is not text
        if text := docx_to_text(raw):
            return text
        raise OSError("a zip-based file that isn't a readable .docx (a spreadsheet or archive?); no text extracted")
    body = to_text(raw, ctype)
    if "json" in ctype:
        return body
    if "xml" in ctype and "html" not in ctype:
        return xml_to_text(body)
    if "html" in ctype or body.lstrip()[:15].lower().startswith(("<!doctype", "<html")):
        text = html_to_text(body)
        if len(text) < MIN_TEXT:  # a bot-wall script inside a real article (archived copies keep it) is fine
            why = "bot-wall page" if BOT_WALL.search(body[:200000]) else "a script-only shell?"
            raise Blocked(f"only {len(text)} characters of text ({why})")
        if len(text) < WALL_MAX and WALL_TEXT.search(text):
            raise Blocked(f"only a security-check page ({len(text)} characters)")
        hrefs = map("".join, re.findall(r"""(?i)\bhref\s*=\s*(?:"([^"]+)"|'([^']+)'|([^\s"'>]+))""", body))
        PDF_LINKS[:] = sorted({urllib.parse.urljoin(final, html.unescape(h)) for h in hrefs if DOC_LINK.search(h)})[:8]
        PAGE_LINKS[:] = page_links(body, final)
        return text
    return body


# ---------- route 2: script-friendly copies of the same document ----------

def google_doc(url: str):
    m = re.search(r"docs\.google\.com/document/(?:u/\d+/)?d/(?!e/)([\w-]{20,})", url)
    if m:
        return [(f"https://docs.google.com/document/d/{m.group(1)}/export?format=txt", None, "Google Doc text export")]
    return []


def federal_register(url: str):
    m = re.search(r"federalregister\.gov/(?:documents|d)/(\d{4})/(\d{2})/(\d{2})/([\w-]+)", url)
    if m:
        y, mo, d, doc = m.groups()
        g = f"https://www.govinfo.gov/content/pkg/FR-{y}-{mo}-{d}/html/{doc}.htm"
        return [(g, g, "govinfo.gov copy of the Federal Register document")]
    return []


EPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest"


def europe_pmc(url: str):
    """Map PMC / PubMed / Europe PMC / DOI URLs to a Europe PMC search query."""
    if m := re.search(r"(PMC\d{4,})", url, re.I):
        return f"PMCID:{m.group(1).upper()}"
    if m := re.search(r"(?:pubmed\.ncbi\.nlm\.nih\.gov/|europepmc\.org/(?:article|abstract)/MED/)(\d{5,})", url):
        return f"EXT_ID:{m.group(1)} AND SRC:MED"
    if m := re.search(r"(10\.\d{4,9}/[^\s?#]+)", urllib.parse.unquote(url)):
        doi = re.sub(r"(/(full|abstract|pdf|epdf))+$", "", m.group(1)).rstrip(".")
        return f'DOI:"{doi}"'
    if m := re.search(r"//(?:www\.)?nature\.com/articles/([\w.-]+)", url):  # its article ids are the DOI's second half
        return f'DOI:"10.1038/{m.group(1).removesuffix(".pdf")}"'
    return None


def try_europe_pmc(query: str, pdf_path: Path):
    q = urllib.parse.urlencode({"query": query, "resultType": "core", "format": "json", "pageSize": 1})
    _, _, raw = http_get(f"{EPMC}/search?{q}", "application/json")
    hits = json.loads(raw).get("resultList", {}).get("result", [])
    if not hits:
        return None
    h = hits[0]
    cite = (f"https://europepmc.org/article/PMC/{h['pmcid']}" if h.get("pmcid")
            else f"https://europepmc.org/article/{h.get('source', 'MED')}/{h.get('id')}")
    head = f"{html_to_text(h.get('title', ''))}\n{h.get('authorString', '')}\n{h.get('journalInfo', {}).get('journal', {}).get('title', '')} {h.get('pubYear', '')}\n"
    if h.get("pmcid"):  # full text: Europe PMC's XML, else the PMC article page (author manuscripts are there too)
        pmc_page = f"https://pmc.ncbi.nlm.nih.gov/articles/{h['pmcid']}/"
        for src, cite_as, route in ((f"{EPMC}/{h['pmcid']}/fullTextXML", cite, "Europe PMC full text"),
                                    (pmc_page, pmc_page, "PMC full text")):
            try:
                final, ctype, raw = http_get(src)
                text = decode(final, ctype, raw, pdf_path)
                if len(text) > 3 * MIN_TEXT:
                    return cite_as, route, head + "\n" + text
            except (Blocked, OSError):
                pass
    abstract = html_to_text(h.get("abstractText", "") or "")
    if not abstract:
        return None
    PAGE_LINKS.clear()  # they belong to a page that was tried before this record, not to the paper
    return cite, "Europe PMC abstract only (no open full text)", head + "\nABSTRACT\n" + abstract


# ---------- route 3: Wayback Machine ----------

def wayback(url: str):
    q = urllib.parse.urlencode({"url": url})
    _, _, raw = http_get(f"https://archive.org/wayback/available?{q}", "application/json")
    snap = json.loads(raw).get("archived_snapshots", {}).get("closest") or {}
    if not snap.get("available") or not str(snap.get("status", "200")).startswith("2"):
        return None
    cite = snap["url"].replace("http://web.archive.org", "https://web.archive.org")
    raw_url = re.sub(r"(/web/\d{14})/", r"\1id_/", cite, count=1)  # id_ = the archived page without the toolbar
    return cite, raw_url, f"Wayback Machine snapshot of {snap.get('timestamp', '?')[:8]}"


# ---------- driver ----------

ERROR_PATH = re.compile(r"/(?:error|404|not-?found|page-?not-?found)(?:\.\w+)?/?$", re.I)


HOME_PATH = re.compile(r"/?(?:[a-z]{2}(?:-[a-z]{2})?/?)?(?:(?:index|default|home)(?:\.\w+)?/?)?", re.I)  # "/", "/en/", "/index.html"


def at_home(url: str) -> bool:
    u = urllib.parse.urlsplit(url)
    return u.path in ("", "/") and not u.query and not u.fragment  # `/#/detail?…` is a real page on some sites


def same_site(a: str, b: str) -> bool:
    one, two = ((urllib.parse.urlsplit(u).hostname or "").removeprefix("www.") for u in (a, b))
    return one == two or one.endswith("." + two) or two.endswith("." + one)  # m.example.org and example.org


def dead_end(url: str, final: str) -> str:
    """Why `final` can't be the page asked for: a deep link that ended at its site's home page or an error page. Else ""."""
    asked, got = urllib.parse.urlsplit(url), urllib.parse.urlsplit(final)
    if at_home(final) and same_site(url, final) and not HOME_PATH.fullmatch(asked.path):
        return "redirected to the site's home page"
    if ERROR_PATH.search(got.path) and not ERROR_PATH.search(asked.path):
        return "redirected to an error page"
    return ""


SAME_PAGE = re.compile(r"/(?:index|default|home|amp|print)(?:\.\w+)?/?$", re.I)  # endings that name a version of the page above them


def moved_note(url: str, final: str) -> str:
    """A warning when a link ended at a page that may not be the source asked for. Else ""."""
    asked, got = urllib.parse.urlsplit(url), urllib.parse.urlsplit(final)
    check = f"({final}). Check that it is the source you meant."
    was, now = (SAME_PAGE.sub("", urllib.parse.unquote(u.path)).strip("/") for u in (asked, got))
    name, place = (re.sub(r"[-_\s]", "", s).lower() for s in (was.rsplit("/", 1)[-1].rsplit(".", 1)[0], now))
    renamed = not (name and name in place)  # else the same page at a new address, such as a blog that moved
    shallower = now.count("/") < was.count("/") and not got.query and not got.fragment and not re.search(r"\d", now)
    if same_site(url, final):
        if renamed and shallower and not DOC_URL.search(url):  # an item that is gone, sent to its section's list
            return f"note: a deep link ended higher up on the same site, perhaps at a list page {check}"
        return ""
    if at_home(final):  # a project that moved, a short link, or a dead page's new owner
        return f"note: this is the home page of another site {check}"
    if DOC_URL.search(url):
        return "" if PDF_LINKS else f"note: a document link ended at a web page on another site {check}"  # with links, main() lists them
    if renamed and shallower:
        return f"note: a deep link ended at what may be a front page of another site {check}"
    return ""


def slug(url: str) -> str:
    p = urllib.parse.urlparse(url)
    s = re.sub(r"[^A-Za-z0-9]+", "-", (p.netloc.replace("www.", "") + p.path).strip("/"))
    return s.strip("-")[:70] or "source"


def free_name(out_dir: Path, name: str, url: str) -> str:
    """The file name for this URL: `name`, or `name` plus a short hash if that file holds another page (?p=1 and ?p=2 share a slug)."""
    path = out_dir / f"{name}.txt"
    first = path.read_text(encoding="utf-8").partition("\n")[0] if path.exists() else ""
    if not first.startswith("# source: ") or first == f"# source: {url}":  # text saved by hand has no header: use it as it is
        return name
    return f"{name}-{hashlib.sha256(url.encode('utf-8', 'surrogatepass')).hexdigest()[:8]}"


def fetch(url: str, pdf_path: Path, log: list):
    """Return (cite_url, route, text) or None. `log` collects one line per attempt."""
    for fetch_url, _, route in google_doc(url):  # a Doc's edit page is an app shell: export first
        try:
            final, ctype, raw = http_get(fetch_url)
            text = decode(final, ctype, raw, pdf_path)
            log.append(f"{route}: OK ({len(text)} chars)")
            return url, route, text
        except (Blocked, OSError) as e:
            log.append(f"{route}: failed ({e})")
    try:
        final, ctype, raw = http_get(url)
        if DOC_URL.search(url) and "html" in ctype and final.rstrip("/") != iri_to_uri(url).rstrip("/"):
            # A document link answered with a landing page: ask once more, now holding that page's session cookie.
            log.append(f"direct: document link redirected to a page ({final}); retrying with its session cookie")
            again = http_get(url, referer=final)
            if "html" not in again[1]:
                final, ctype, raw = again
        if reason := dead_end(url, final):
            raise Blocked(f"{reason}: {final}")
        text = decode(final, ctype, raw, pdf_path)
        is_page = (not raw.startswith((b"%PDF-", b"PK\x03\x04"))  # as decode() tells: some servers label a PDF as HTML
                   and ("html" in ctype or raw.lstrip()[:15].lower().startswith((b"<!doctype", b"<html"))))
        if (DOC_URL.search(url) and is_page and not same_site(url, final) and len(text) < 3000
                and not PDF_LINKS and not ARTICLE_META.search(raw)):
            # An archive that moved sends every old PDF link to its new front page: an older copy may still have the document.
            raise Blocked(f"document link redirected to a short page on another site, with no document link found on it: {final}")
        log.append(f"direct: OK ({len(text)} chars)")
        if is_page and (note := moved_note(url, final)):
            log.append(note)
        return (url if DOC_URL.search(url) and not is_page else final), "direct", text
    except Blocked as e:
        log.append(f"direct: blocked ({e})")
    except OSError as e:
        log.append(f"direct: failed ({e})")

    for fetch_url, cite, route in federal_register(url):
        try:
            final, ctype, raw = http_get(fetch_url)
            text = decode(final, ctype, raw, pdf_path)
            log.append(f"{route}: OK ({len(text)} chars)")
            return cite or url, route, text
        except (Blocked, OSError) as e:
            log.append(f"{route}: failed ({e})")

    if query := europe_pmc(url):
        try:
            if got := try_europe_pmc(query, pdf_path):
                log.append(f"{got[1]}: OK ({len(got[2])} chars)")
                return got
            log.append(f"Europe PMC ({query}): no record")
        except (Blocked, OSError, ValueError) as e:
            log.append(f"Europe PMC ({query}): failed ({e})")

    try:
        snap = wayback(url)
        if snap:
            cite, raw_url, route = snap
            final, ctype, raw = http_get(raw_url)
            text = decode(final, ctype, raw, pdf_path)
            log.append(f"{route}: OK ({len(text)} chars)")
            return cite, route, text
        log.append("Wayback Machine: no snapshot")
    except (Blocked, OSError, ValueError) as e:
        log.append(f"Wayback Machine: failed ({e})")
    return None


def find(text: str, patterns: list, context: int = 160, limit: int = 5) -> None:
    flat = re.sub(r"\s+", " ", text)
    for pat in patterns:
        hits = list(re.finditer(pat, flat, re.I))
        print(f"\n--find {pat!r}: {len(hits)} match(es)" + (f", showing {limit} (--max N for more)" if len(hits) > limit else ""))
        for m in hits[:limit]:
            print(f"  …{flat[max(0, m.start() - context):m.end() + context]}…")


def main() -> None:
    global DEADLINE
    DEADLINE = time.monotonic() + RUN_LIMIT
    args, finds, name, refresh, show_links, limit = [], [], None, False, False, 5
    it = iter(sys.argv[1:])
    for a in it:
        if a == "--find":
            finds.append(next(it, ""))
        elif a == "--max":
            n = next(it, "")
            if not n.isdigit() or int(n) < 1:
                sys.exit("--max needs a whole number, e.g. --max 20")
            limit = int(n)
        elif a == "--name":
            name = next(it, None)
        elif a == "--refresh":
            refresh = True
        elif a == "--links":
            show_links = True
        elif a.startswith("--"):
            sys.exit(__doc__)
        else:
            args.append(a)
    if len(args) != 2:
        sys.exit(__doc__)
    vid, url = args
    if not re.fullmatch(r"[\w-]{6,20}", vid):
        sys.exit(f"not a video id: {vid!r}")
    out_dir = ROOT / "cache" / vid / "src"
    out_dir.mkdir(parents=True, exist_ok=True)
    name = free_name(out_dir, re.sub(r"[^\w.-]+", "-", name or slug(url)), url)
    txt_path, pdf_path = out_dir / f"{name}.txt", out_dir / f"{name}.pdf"
    links_path = out_dir / f"{name}.links.txt"

    if txt_path.exists() and not refresh:
        text = txt_path.read_text(encoding="utf-8")
        header = "".join(l for l in text.splitlines(True)[:4] if l.startswith("# "))
        print(f"cached: {txt_path.relative_to(ROOT)} (use --refresh to fetch again)\n{header.rstrip()}")
    else:
        log = []
        pdf_path.unlink(missing_ok=True)  # so a stale PDF can't hide a landing page
        got = fetch(url, pdf_path, log)
        for line in log:
            print("  " + line)
        if not got:
            print(f"FAILED: no route returned text for {url}\n"
                  "Next: open it in a browser (AGENTS.md, Browser fallback), or find another source. "
                  "If you cite it anyway, say in the report that the page couldn't be read by script.")
            sys.exit(1)
        cite, route, body = got
        text = f"# source: {url}\n# read via: {route}\n# cite: {cite}\n\n{body}\n"
        txt_path.write_text(text, encoding="utf-8")
        links_path.unlink(missing_ok=True)
        if PAGE_LINKS:
            links_path.write_text("".join(f"{i}. {t or '(no text)'} | {u}\n" for i, (t, u) in enumerate(PAGE_LINKS, 1)),
                                  encoding="utf-8")
        print(f"OK: {route}\n  saved: {txt_path.relative_to(ROOT)} ({len(body)} chars)\n  cite:  {cite}")
        if PAGE_LINKS:
            print(f"  links: {links_path.relative_to(ROOT)} ({len(PAGE_LINKS)} outbound; print them with --links)")
        if body.startswith("[") and "PDF" in body[:40]:
            print("  note: " + body.strip("[]").replace("\n", "\n        "))
        if len(body) < 3000 and LOADING_TEXT.search(body):
            print("  note: short page with a loading message: its scripts may load the article, so the text saved is probably "
                  "not the article. Read it before citing it; if the article is missing, open the page in a browser.")
        landing = DOC_URL.search(url) and not pdf_path.exists()  # asked for a document, got a page
        if PDF_LINKS and (landing or len(body) < 3000) and (route == "direct" or route.startswith("Wayback")):
            print("  note: " + ("a document link returned this page instead of the document. " if landing else
                                "short page that links to documents. ") + "If it is a landing page, fetch the document itself:")
            for link in PDF_LINKS:
                print(f"    document on the page: {link}")
        if route.startswith("Europe PMC abstract"):
            print("  note: abstract only. Confirm figures from the full text before citing them as in the paper.")
    if show_links:
        print(f"\n--links ({links_path.name}):")
        print(links_path.read_text(encoding="utf-8").rstrip() if links_path.exists() else "  none saved (not an HTML page)")
    if finds:
        page = text.partition("\n\n")[2] if text.startswith("# source: ") else text  # without the header lines
        find(page, finds, limit=limit)


if __name__ == "__main__":
    main()
