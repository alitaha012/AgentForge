"""Turn an uploaded file, a pasted text or a web page into plain text.

Everything here is defensive: files and pages come from outside, so sizes are
capped, binary files are refused, and Word files are read with a regular
expression rather than an XML parser (a hostile document cannot make that
expand into gigabytes). Web pages are fetched the same careful way result
delivery and connectors are: public addresses only, pinned to the address we
checked, every redirect re-checked, size and time limited.
"""
from __future__ import annotations

import html
import http.client
import re
import socket
import ssl
import zipfile
from html.parser import HTMLParser
from io import BytesIO
from typing import Tuple
from urllib.parse import urljoin, urlparse

from ..mcp import client as net

MAX_PAGES = 500
MAX_DOCX_XML = 20_000_000
MAX_FETCH = 2_000_000
MAX_HOPS = 3
FETCH_TIMEOUT_S = 20

TEXT_EXT = {".txt", ".md", ".markdown", ".rst", ".csv", ".tsv", ".json", ".log",
            ".yaml", ".yml", ".ini", ".cfg", ".xml"}
HTML_EXT = {".html", ".htm", ".xhtml"}
SUPPORTED = sorted(TEXT_EXT | HTML_EXT | {".pdf", ".docx"})


class ExtractError(Exception):
    """Why a file or page could not be read; the message is safe to show."""


def decode(data: bytes) -> str:
    if b"\x00" in data[:4096] and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise ExtractError("That looks like a binary file, not text.")
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    # Arabic text saved by older Windows tools is often Windows-1256.
    text = data.decode("cp1256", errors="replace")
    if text.count("�") > max(5, len(text) // 50):
        raise ExtractError("That file's text encoding could not be read.")
    return text


class _Text(HTMLParser):
    _BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6",
              "section", "article", "table", "ul", "ol", "pre", "blockquote"}
    _SKIP = {"script", "style", "noscript", "template", "svg", "head"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list = []
        self.title = ""
        self._skip = 0
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self._in_title = True
        if tag in self._SKIP and tag != "head":
            self._skip += 1
        if tag in self._BLOCK:
            self.out.append("\n")
        if tag.startswith("h") and len(tag) == 2 and tag[1].isdigit():
            self.out.append("\n# ")

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if tag in self._SKIP and tag != "head" and self._skip:
            self._skip -= 1
        if tag in self._BLOCK:
            self.out.append("\n")

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        if not self._skip and not self._in_title:
            self.out.append(data)


def html_to_text(raw: str) -> Tuple[str, str]:
    """(text, title). Headings become markdown '# ' lines so passages can
    carry the section they came from."""
    p = _Text()
    try:
        p.feed(raw)
        p.close()
    except Exception:
        pass
    text = re.sub(r"[ \t\r\f\v]+", " ", "".join(p.out))
    text = re.sub(r" ?\n ?", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text, " ".join(p.title.split())[:200]


def docx_text(data: bytes) -> str:
    try:
        z = zipfile.ZipFile(BytesIO(data))
        info = z.getinfo("word/document.xml")
    except (zipfile.BadZipFile, KeyError):
        raise ExtractError("That is not a readable Word (.docx) file.")
    if info.file_size > MAX_DOCX_XML:
        raise ExtractError("That Word file is too large to read.")
    xml = z.read(info).decode("utf-8", errors="replace")
    paras = []
    for m in re.finditer(r"<w:p[ >].*?</w:p>", xml, re.S):
        p = m.group(0)
        style = re.search(r'<w:pStyle w:val="([^"]*)"', p)
        pieces = re.findall(
            r"<w:t(?: [^>]*)?>([^<]*)</w:t>|<w:(tab)\s*/>|<w:(br)\s*/>", p)
        text = "".join(html.unescape(t) if t else ("\t" if tab else "\n")
                       for t, tab, _br in pieces)
        text = text.strip()
        if not text:
            continue
        level = re.match(r"Heading(\d)", style.group(1)) if style else None
        paras.append(("#" * int(level.group(1)) + " " if level else "") + text)
    return "\n\n".join(paras)


def pdf_text(data: bytes) -> str:
    try:
        from pypdf import PdfReader
    except ImportError:
        raise ExtractError("Reading PDFs needs the pypdf package "
                           "(pip install pypdf).")
    try:
        reader = PdfReader(BytesIO(data))
        if reader.is_encrypted:
            raise ExtractError("That PDF is password-protected.")
        pages = []
        for page in reader.pages[:MAX_PAGES]:
            pages.append((page.extract_text() or "").strip())
    except ExtractError:
        raise
    except Exception:
        raise ExtractError("That PDF could not be read.")
    if not any(pages):
        raise ExtractError("That PDF has no text in it (it may be a scan).")
    return "\f".join(pages)


def from_bytes(name: str, data: bytes) -> Tuple[str, str, str]:
    """(text, kind, suggested title) for an uploaded file."""
    ext = ("." + name.rsplit(".", 1)[-1].lower()) if "." in name else ""
    title = name.rsplit("/", 1)[-1][:200] or "Untitled"
    if ext == ".pdf":
        return pdf_text(data), "pdf", title
    if ext == ".docx":
        return docx_text(data), "docx", title
    if ext in HTML_EXT:
        text, page_title = html_to_text(decode(data))
        return text, "html", page_title or title
    if ext in TEXT_EXT or not ext:
        return decode(data), ext.lstrip(".") or "text", title
    raise ExtractError(f"{ext} files are not supported. Use one of: "
                       + ", ".join(SUPPORTED) + ".")


def _get(url: str) -> Tuple[int, dict, bytes]:
    reason = net.check_url(url)
    if reason:
        raise ExtractError(reason)
    p = urlparse(url)
    https = p.scheme == "https"
    port = p.port or (443 if https else 80)
    try:
        addrs = net._resolve(p.hostname, port)
    except net.McpError as e:
        raise ExtractError(str(e))
    sock = None
    try:
        sock = socket.create_connection((addrs[0], port), timeout=FETCH_TIMEOUT_S)
        if https:
            sock = ssl.create_default_context().wrap_socket(
                sock, server_hostname=p.hostname)
        conn = http.client.HTTPSConnection if https else http.client.HTTPConnection
        c = conn(p.hostname, port, timeout=FETCH_TIMEOUT_S)
        c.sock = sock
        path = (p.path or "/") + (("?" + p.query) if p.query else "")
        c.request("GET", path, headers={
            "User-Agent": "agentforge-knowledge/1.0", "Accept": "text/html,text/plain,*/*;q=0.5",
            "Accept-Encoding": "identity"})
        r = c.getresponse()
        data = r.read(MAX_FETCH + 1)
        headers = {k.lower(): v for k, v in r.getheaders()}
        status = r.status
        c.close()
    except (OSError, http.client.HTTPException):
        raise ExtractError("That page could not be reached.")
    finally:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
    if len(data) > MAX_FETCH:
        raise ExtractError("That page is too large (over 2 MB).")
    return status, headers, data


def fetch_page(url: str) -> Tuple[str, str]:
    """(text, title) of a public web page. Redirects are followed a few
    hops, each one checked like the first."""
    url = (url or "").strip()
    for _ in range(MAX_HOPS + 1):
        status, headers, data = _get(url)
        if status in (301, 302, 303, 307, 308) and headers.get("location"):
            url = urljoin(url, headers["location"])
            continue
        break
    else:
        raise ExtractError("That address redirects too many times.")
    if status != 200:
        raise ExtractError(f"That page answered with status {status}.")
    ctype = headers.get("content-type", "").split(";")[0].strip().lower()
    if ctype in ("text/html", "application/xhtml+xml", ""):
        text, title = html_to_text(decode(data))
        return text, title or urlparse(url).netloc
    if ctype.startswith("text/") or ctype in ("application/json",):
        return decode(data), urlparse(url).netloc + urlparse(url).path
    raise ExtractError(f"That address returns {ctype or 'an unknown type'}, "
                       "which can't be read as text. Upload the file instead.")
