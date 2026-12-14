"""Citation checker: prove every stated number in a part sheet is printed on its cited datasheet page.

Datasheet PDFs are fetched into the private state directory (never the repository), text is extracted
per page, and every `kind: stated` value's min/typ/max must appear on the cited page. A number found
only on a neighbouring page is reported (printed page numbers often differ from PDF page indexes by
one or two); a number found nowhere is a failure unless the value carries a `citation_note` that
explains the transcription (for example "printed as 500 mA").
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import struct
import tempfile
import urllib.request
import zlib
from pathlib import Path

NUMERIC = ("min", "typ", "max")
DASHES = dict.fromkeys(map(ord, "−–—‐‑"), "-")
_TEXT_CACHE = {}
_GLYPH = re.compile(r"/G([0-9]{2,3})")


def _glyph(m):
    n = int(m.group(1))
    return bytes([n]).decode("cp1252", errors="replace") if 32 <= n < 256 else " "


def write_png(path, width, height, buffer, stride, channels):
    """Write an 8-bit RGB or RGBA bitmap, ignoring padding at the end of each row."""
    pixels = memoryview(buffer).cast("B")
    row_bytes = width * channels
    if (channels not in (3, 4) or width <= 0 or height <= 0
            or stride < row_bytes or len(pixels) < stride * height):
        raise ValueError("Invalid RGB or RGBA bitmap dimensions or stride")

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    scanlines = b"".join(b"\0" + pixels[start:start + row_bytes].tobytes()
                         for start in range(0, stride * height, stride))
    header = struct.pack(">IIBBBBB", width, height, 8, 2 if channels == 3 else 6, 0, 0, 0)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(b"\x89PNG\r\n\x1a\n")
            stream.write(chunk(b"IHDR", header))
            stream.write(chunk(b"IDAT", zlib.compress(scanlines)))
            stream.write(chunk(b"IEND", b""))
            stream.close()
            temp.replace(path)
        finally:
            stream.close()
            temp.unlink(missing_ok=True)


def fetch_pdf(source, cache_dir):
    """Return (path, sha256) for a private PDF or a PDF downloaded from HTTPS."""
    cache_dir = Path(cache_dir)
    if re.match(r"https?://", str(source)):
        if not str(source).startswith("https://"):
            raise ValueError("Only https datasheet URLs are fetched")
        cache_dir.mkdir(parents=True, exist_ok=True)
        path, receipt = _download_paths(source, cache_dir)
        digest = downloaded_hash(source, cache_dir)
        if digest and path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == digest:
            return path, digest
        req = urllib.request.Request(str(source), headers={"User-Agent": "Mozilla/5.0 (datasheet citation check)",
                                                           "Accept": "application/pdf,*/*"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            if not resp.geturl().startswith("https://"):
                raise ValueError("Datasheet downloads must stay on HTTPS")
            data = resp.read(60 * 1024 * 1024)
        digest = _pdf_hash(data)
        _atomic_bytes(path, data)
        _atomic_bytes(receipt, digest.encode("ascii"))
        return path, digest
    else:
        path = _private_path(Path(source), cache_dir)
        if not path.is_file():
            raise ValueError(f"PDF not found: {source}")
    return path, _pdf_hash(path.read_bytes())


def _private_path(path, cache_dir):
    if ".." in path.parts or not path.resolve().is_relative_to(cache_dir.parent.resolve()):
        raise ValueError("PDF paths must stay inside the private state directory without traversal")
    return path.resolve()


def _download_paths(url, cache_dir):
    key = hashlib.sha256(str(url).encode("utf-8")).hexdigest()
    return tuple(_private_path(cache_dir / f"{key}.{ext}", cache_dir) for ext in ("pdf", "sha256"))


def downloaded_hash(url, cache_dir):
    """Read the digest recorded after downloading this exact URL over HTTPS."""
    _, receipt = _download_paths(url, Path(cache_dir))
    if receipt.is_file():
        digest = receipt.read_text(encoding="utf-8")
        if re.fullmatch(r"[0-9a-f]{64}", digest):
            return digest
    return None


def _atomic_bytes(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(data)
            stream.close()
            temp.replace(path)
        finally:
            stream.close()
            temp.unlink(missing_ok=True)


def _pdf_hash(data):
    if not re.match(rb"%PDF-[0-9]+\.[0-9]+[\r\n]", data) or not data.rstrip().endswith(b"%%EOF"):
        raise ValueError("Source is not a PDF. Use the direct datasheet PDF link.")
    return hashlib.sha256(data).hexdigest()


def page_texts(path, *, sha256=None):
    """Text of every page (index 0 = PDF page 1), normalised dashes and spaces. Cached per file hash."""
    data = Path(path).read_bytes()
    key = _pdf_hash(data)
    if sha256 and key != sha256:
        raise ValueError("PDF changed since its SHA-256 was recorded")
    if key not in _TEXT_CACHE:
        import logging
        from pypdf import PdfReader  # imported lazily: only the citation tools need it
        logging.getLogger("pypdf").setLevel(logging.ERROR)
        reader = PdfReader(io.BytesIO(data))
        pages = []
        for page in reader.pages:
            try:
                text = page.extract_text() or ""
            except Exception:  # a damaged page must not hide the others
                text = ""
            text = _GLYPH.sub(_glyph, text)  # fonts exported as /G53 glyph names (older IR/Infineon sheets)
            pages.append(re.sub(r"[ \t ]+", " ", text.translate(DASHES)))
        if not pages:
            raise ValueError("PDF has no readable pages")
        _TEXT_CACHE[key] = pages
    return _TEXT_CACHE[key]


def identifies_part(pages, identity):
    """A local copy must identify the maker and part number in its PDF text."""
    text = "\n".join(pages).casefold()
    for field in ("manufacturer", "part_number"):
        words = re.findall(r"[^\W_]+", identity.get(field, "").casefold())
        pattern = r"[^\w]*".join(re.escape(word) for word in words)
        if not words or not re.search(rf"(?<!\w){pattern}(?!\w)", text):
            return False
    return True


def extract(path, pages="", find=None, max_chars=40000):
    """Page-marked text for the model to read: selected pages (e.g. "1-3,7") and/or pages containing any `find` term."""
    texts = page_texts(path)
    chosen = set()
    for part in filter(None, (pages or "").replace(" ", "").split(",")):
        a, _, b = part.partition("-")
        chosen.update(range(int(a), int(b or a) + 1))
    for term in find or []:
        chosen.update(i + 1 for i, t in enumerate(texts) if term.lower() in t.lower())
    if not chosen:
        chosen = set(range(1, min(len(texts), 6) + 1))
    out, used = [], 0
    for n in sorted(p for p in chosen if 1 <= p <= len(texts)):
        block = f"=== PDF page {n} ===\n{texts[n - 1]}\n"
        if used + len(block) > max_chars:
            out.append(f"=== truncated: ask for fewer pages (stopped before page {n}) ===")
            break
        out.append(block)
        used += len(block)
    return {"page_count": len(texts), "pages": sorted(chosen), "text": "".join(out)}


def number_patterns(x):
    """Regexes that match x as printed: 3.6 / 3.60, 0.5 / .5, -0.3 / – 0.3, 1000 / 1,000 / 1 000."""
    forms = set()
    for v in {x, abs(x)}:
        s = f"{v:.6f}".rstrip("0").rstrip(".") if isinstance(v, float) else str(v)
        forms.add(s)
        if s.startswith("0."):
            forms.add(s[1:])
        if "." not in s and len(s.lstrip("-")) > 3:
            digits = s.lstrip("-")
            grouped = f"{int(digits):,}"
            forms.update({grouped, grouped.replace(",", " ")})
    pats = []
    for f in forms:
        body = re.escape(f).replace(r"\-", r"-\s?")
        tail = r"(?:\.0+)?" if "." not in f else r"0*"
        pats.append(re.compile(rf"(?<![\d.]){body}{tail}(?![\d])"))
    return pats


def _found(x, text):
    return any(p.search(text) for p in number_patterns(x))


def _values(node, path=""):
    if isinstance(node, dict):
        if "kind" in node and node is not None:
            yield path, node
        for k, v in node.items():
            if k != "derived":
                yield from _values(v, f"{path}.{k}" if path else k)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _values(v, f"{path}[{i}]")


def verify_sheet(sheet, pdfs, near=2):
    """Check stated values against their PDFs. pdfs = {source_id: path}. Returns per-value results and a summary."""
    return verify_sheet_text(sheet, {sid: page_texts(p) for sid, p in pdfs.items()}, near)


def verify_sheet_text(sheet, texts, near=2):
    offsets = {s.get("id"): int(s.get("page_offset", 0)) for s in sheet.get("sources", [])}
    results = []
    for path, v in _values(sheet):
        kind = v.get("kind")
        nums = [(k, v[k]) for k in NUMERIC if isinstance(v.get(k), (int, float)) and not isinstance(v.get(k), bool)]
        if kind != "stated" or not nums:
            continue
        sid, page = v.get("source"), v.get("page")
        row = {"path": path, "source": sid, "page": page, "numbers": dict(nums)}
        if sid not in texts:
            row["status"] = "no_pdf"
            results.append(row)
            continue
        pages = texts[sid]
        idx = (page if isinstance(page, int) else -1) + offsets.get(sid, 0)
        missing = [k for k, x in nums if not (1 <= idx <= len(pages) and _found(x, pages[idx - 1]))]
        if not missing:
            row["status"] = "verified"
        else:
            nearby = [n for n in range(max(1, idx - near), min(len(pages), idx + near) + 1)
                      if n != idx and all(_found(x, pages[n - 1]) for k, x in nums if k in missing)]
            anywhere = [n for n in range(1, len(pages) + 1) if all(_found(x, pages[n - 1]) for k, x in nums if k in missing)]
            if v.get("citation_note"):  # an explicit, reviewed transcription note wins; keep the evidence visible
                row.update(status="explained", missing=missing, note=v["citation_note"], also_found_on_pdf_pages=nearby or anywhere[:8])
            elif nearby:
                row.update(status="page_mismatch", found_on_pdf_pages=nearby,
                           fix=f"Cited page {page} but printed on PDF page {nearby[0]}: correct the page or set the source's page_offset")
            else:
                row.update(status="not_found", missing=missing, found_elsewhere_on_pdf_pages=anywhere[:8],
                           fix="Not printed on the cited page: re-read the datasheet, fix the number or page, or add citation_note "
                               "explaining the transcription (unit conversion, table formula)")
        results.append(row)
    counts = {}
    for r in results:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    checked = sum(1 for r in results if r["status"] != "no_pdf")
    return {"sheet": sheet.get("id"), "checked": checked, "counts": counts,
            "passed": counts.get("verified", 0) > 0 and not any(r["status"] in ("not_found", "page_mismatch") for r in results),
            "problems": [r for r in results if r["status"] in ("not_found", "page_mismatch", "no_pdf")],
            "results": results}


def stamp(sheet, report, date):
    """Record a passed citation check in the sheet's review block."""
    sheet.setdefault("review", {})["citations"] = {
        "checked": date, "values_checked": report["checked"], "counts": report["counts"],
        "status": report["status"], "pdf_sha256": report["pdf_sha256"], "provenance": report["provenance"],
        "unavailable_sources": report["unavailable_sources"], "tool": "scripts/citations.py"}
    return sheet


if __name__ == "__main__":  # python scripts/citations.py sheet.json src-1=path.pdf
    import sys
    sheet = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    pdfs = dict(a.split("=", 1) for a in sys.argv[2:])
    rep = verify_sheet(sheet, pdfs)
    print(json.dumps({k: rep[k] for k in ("sheet", "checked", "counts", "passed", "problems")}, ensure_ascii=False, indent=2))
