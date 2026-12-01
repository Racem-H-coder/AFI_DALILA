"""Extract text, articles, allowed/forbidden activities, and zone metadata from all 23 PDFs
in data/cahier_charges/ into data/zone_cahiers_index.json.

Uses pypdf text extraction first, and optionally falls back to PyMuPDF + native Windows French OCR
(backend/db/win_ocr.ps1) for scanned image PDFs so Dalila can cite exact zone articles.

Usage:
    python backend/db/index_cahiers.py
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pypdf import PdfReader

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
CAHIERS_DIR = PROJECT_ROOT / "data" / "cahier_charges"
DB_PATH = PROJECT_ROOT / "data" / "afi.db"
OUTPUT_PATH = PROJECT_ROOT / "data" / "zone_cahiers_index.json"
WIN_OCR_SCRIPT = Path(__file__).resolve().parent / "win_ocr.ps1"

# Max pages per scanned PDF to OCR by default; flagship demo zones always get 100% full-page OCR
OCR_MAX_PAGES_PER_PDF = 12
FLAGSHIP_ZONE_CODES = {"930209", "930506", "932107"}  # Mghira III, Soliman, Sbikha
OCR_DPI = 150

TOC_LINE_RE = re.compile(r"\.{4,}\s*\d+\s*$", flags=re.M)


def _is_toc_page(text: str) -> bool:
    """Detect Table of Contents / Sommaire pages so they are excluded from normative clause extraction."""
    if not text:
        return False
    low = text.lower()
    if any(hdr in low[:300] for hdr in ("sommaire", "table des mati", "table de mati")):
        return True
    # Multiple dotted leader lines ending in page numbers
    if len(TOC_LINE_RE.findall(text)) >= 4:
        return True
    return False

ALLOWED_PATTERNS = [
    r"activit[eé]s?\s+autoris[eé]es?",
    r"activit[eé]s?\s+admises?",
    r"industries?\s+autoris[eé]es?",
    r"destin[eé]e?\s+(?:exclusivement\s+)?aux?\s+",
    r"vocation\s+(?:de\s+la\s+zone|industrielle|principale)",
    r"peuvent\s+[eê]tre\s+implant[eé]es?",
    r"types?\s+d['’]activit[eé]s?",
    r"secteurs?\s+d['’]activit[eé]s?",
    r"الأنشطة\s+(?:المرخصة|المسموح\s+بها|المقبولة)",
]

FORBIDDEN_PATTERNS = [
    r"activit[eé]s?\s+interdites?",
    r"activit[eé]s?\s+exclues?",
    r"sont\s+interdit(?:e|es|s)?",
    r"est\s+interdit(?:e)?",
    r"ne\s+sont\s+pas\s+autoris[eé]es?",
    r"prohib[eé]e?s?",
    r"polluantes?",
    r"nuisances?",
    r"dangereu(?:x|ses?)",
    r"insalubres?",
    r"tanneries?",
    r"huileries?",
    r"الأنشطة\s+(?:الممنوعة|المحظورة)",
]

ARTICLE_HEADER_RE = re.compile(
    r"(?m)^\s*((?:ARTICLE|Article|Art\.?)\s*\d+[\w\.\-]*|CHAPITRE\s+[IVX\d]+|TITRE\s+[IVX\d]+|الفصل\s*(?:الأول|الثاني|الثالث|الرابع|الخامس|\d+))\s*[:\-–—]?\s*(.*)$"
)


def load_zones_lookup(db_path: Path) -> dict[str, dict[str, Any]]:
    """Load zone metadata keyed by string code_zone from data/afi.db."""
    if not db_path.exists():
        return {}
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    lookup: dict[str, dict[str, Any]] = {}
    for row in cur.execute(
        """
        SELECT code_zone, zone_libelle_francais, zone_libelle_arabe,
               gouv_id, zone_sup_total, zone_sup_amenager,
               zone_devReg, prixunitaire, datecreation
        FROM zones
        """
    ):
        lookup[str(row["code_zone"])] = dict(row)
    conn.close()
    return lookup


def parse_filename(filename: str) -> dict[str, Any]:
    """Parse `<code_zone>__cc-<slug>-<year>.pdf` style filenames."""
    stem = Path(filename).stem
    zone_code = ""
    rest = stem
    if "__" in stem:
        zone_code, rest = stem.split("__", 1)
    else:
        m = re.match(r"^(\d+)[_\-\s]+(.+)$", stem)
        if m:
            zone_code, rest = m.group(1), m.group(2)

    year_match = re.search(r"\b(19\d{2}|20\d{2})\b", rest)
    year = int(year_match.group(1)) if year_match else None

    clean_name = re.sub(r"^cc[\-_]+", "", rest, flags=re.I)
    clean_name = re.sub(r"[\-_]*compressed$", "", clean_name, flags=re.I)
    if year:
        clean_name = re.sub(rf"[\-_]*{year}", "", clean_name)
    clean_name = re.sub(r"[\-_]+", " ", clean_name).strip().title()

    return {
        "zone_code": zone_code.strip(),
        "slug_name": clean_name or stem,
        "year": year,
    }


def extract_matching_snippets(
    pages_text: list[tuple[int, str]],
    patterns: list[str],
    max_items: int = 30,
) -> list[dict[str, Any]]:
    """Extract concise contextual snippets around regex matches with page numbers (excluding TOC pages)."""
    combined = re.compile("|".join(patterns), flags=re.I)
    results: list[dict[str, Any]] = []
    seen: set[str] = set()

    for page_num, text in pages_text:
        if not text or _is_toc_page(text):
            continue
        for match in combined.finditer(text):
            start = max(0, match.start() - 120)
            end = min(len(text), match.end() + 900)
            snippet = re.sub(r"\s+", " ", text[start:end]).strip()
            key = snippet[:90].lower()
            if key in seen:
                continue
            seen.add(key)
            results.append({"page": page_num, "excerpt": snippet})
            if len(results) >= max_items:
                return results
    return results


def extract_key_articles(pages_text: list[tuple[int, str]], max_articles: int = 90) -> list[dict[str, Any]]:
    """Extract structured article headers and excerpts with page numbers (excluding TOC pages)."""
    articles: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for page_num, text in pages_text:
        if not text or _is_toc_page(text):
            continue
        matches = list(ARTICLE_HEADER_RE.finditer(text))
        for idx, m in enumerate(matches):
            art_id = re.sub(r"\s+", " ", m.group(1)).strip()
            title = re.sub(r"\s+", " ", m.group(2)).strip()[:140]
            body_start = m.end()
            body_end = matches[idx + 1].start() if idx + 1 < len(matches) else min(len(text), body_start + 1800)
            excerpt = re.sub(r"\s+", " ", text[body_start:body_end]).strip()[:1800]

            dedup_key = f"{art_id.lower()}:{page_num}"
            if dedup_key in seen_ids:
                continue
            seen_ids.add(dedup_key)

            articles.append(
                {
                    "article": art_id,
                    "title": title,
                    "page": page_num,
                    "excerpt": excerpt,
                }
            )
            if len(articles) >= max_articles:
                return articles
    return articles


def extract_urban_rules(full_text: str) -> dict[str, str]:
    """Extract common urbanism/building metrics (COS, CUF, height, setbacks, deadlines) if present."""
    rules: dict[str, str] = {}
    if not full_text:
        return rules
    patterns = {
        "cos": r"(?:C\.?O\.?S\.?|coefficient\s+d['’]occupation\s+du\s+sol)[^.\n]{0,80}",
        "cuf": r"(?:C\.?U\.?F\.?|coefficient\s+d['’]utilisation\s+fonci[eè]re)[^.\n]{0,80}",
        "hauteur_max": r"hauteur\s+maximale[^.\n]{0,80}",
        "delai_realisation": r"d[eé]lai\s+(?:de\s+r[eé]alisation|d['’]ex[eé]cution|d['’]ach[eè]vement)[^.\n]{0,90}",
    }
    for key, pat in patterns.items():
        m = re.search(pat, full_text, flags=re.I)
        if m:
            rules[key] = re.sub(r"\s+", " ", m.group(0)).strip()[:180]
    return rules


def run_windows_ocr_batch(image_dir: Path, out_json: Path) -> dict[str, str]:
    """Run Windows native French OCR over all PNGs in image_dir."""
    if os.name != "nt" or not WIN_OCR_SCRIPT.exists():
        return {}
    cmd = [
        "powershell",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(WIN_OCR_SCRIPT),
        "-ImageDir",
        str(image_dir),
        "-OutJson",
        str(out_json),
        "-LanguageTag",
        "fr-FR",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0 or not out_json.exists():
        return {}
    raw = out_json.read_text(encoding="utf-8-sig")
    data = json.loads(raw)
    return data if isinstance(data, dict) else {}


def _load_ocr_cache_pages(ocr_cache_dir: Path, pdf_stem: str, page_count: int) -> list[tuple[int, str]] | None:
    """Load pre-computed full-page OCR text from `<ocr_cache_dir>/<pdf_stem>/pages.json`."""
    pjson = ocr_cache_dir / pdf_stem / "pages.json"
    if not pjson.exists():
        return None
    try:
        raw = json.loads(pjson.read_text(encoding="utf-8-sig"))
    except Exception:
        return None
    if not isinstance(raw, dict) or not raw:
        return None
    pages_by_num: dict[int, str] = {}
    for k, v in raw.items():
        m = re.search(r"(\d+)", str(k))
        if m:
            pages_by_num[int(m.group(1))] = str(v or "")
    if not pages_by_num:
        return None
    total = max(page_count, max(pages_by_num.keys()))
    return [(p, pages_by_num.get(p, "")) for p in range(1, total + 1)]


def index_all_cahiers(
    cahiers_dir: Path = CAHIERS_DIR,
    db_path: Path = DB_PATH,
    output_path: Path = OUTPUT_PATH,
    only_zone_codes: set[str] | None = None,
    full_pages: bool = False,
    ocr_cache_dir: Path | None = None,
) -> dict[str, Any]:
    pdfs = sorted(cahiers_dir.glob("*.pdf"))
    zones_lookup = load_zones_lookup(db_path)

    existing_by_file: dict[str, dict[str, Any]] = {}
    if only_zone_codes and output_path.exists():
        try:
            prev = json.loads(output_path.read_text(encoding="utf-8"))
            for item in prev.get("cahiers", []):
                existing_by_file[item["filename"]] = item
        except Exception:
            pass

    # First pass: read native text & detect scanned PDFs (using ocr_cache_dir if provided)
    pdf_records: list[dict[str, Any]] = []
    scanned_indices: list[int] = []

    for idx, pdf_path in enumerate(pdfs):
        meta = parse_filename(pdf_path.name)
        if only_zone_codes and meta["zone_code"] not in only_zone_codes and pdf_path.name in existing_by_file:
            pdf_records.append({"reuse_entry": existing_by_file[pdf_path.name], "pdf_path": pdf_path})
            continue
        pages_text: list[tuple[int, str]] = []
        page_count = 0
        error_msg: str | None = None
        try:
            reader = PdfReader(str(pdf_path))
            page_count = len(reader.pages)
            for i, page in enumerate(reader.pages):
                pages_text.append((i + 1, page.extract_text() or ""))
        except Exception as exc:
            error_msg = str(exc)

        full_text = "\n\n".join(t for _, t in pages_text if t.strip())
        alnum_chars = len(re.findall(r"[A-Za-z0-9\u0600-\u06FF]", full_text))
        is_scanned = (error_msg is None) and (alnum_chars < 150)
        ocr_processed = 0

        if is_scanned and ocr_cache_dir is not None:
            cached = _load_ocr_cache_pages(ocr_cache_dir, pdf_path.stem, page_count)
            if cached is not None:
                pages_text = cached
                ocr_processed = len(cached)
            else:
                scanned_indices.append(idx)
        elif is_scanned:
            scanned_indices.append(idx)

        pdf_records.append(
            {
                "pdf_path": pdf_path,
                "zone_code": meta["zone_code"],
                "page_count": page_count,
                "pages_text": pages_text,
                "is_scanned": is_scanned,
                "error": error_msg,
                "ocr_pages_processed": ocr_processed,
            }
        )

    # Second pass: batch Windows native OCR on scanned PDFs (100% of pages for flagship zones or full_pages=True)
    if scanned_indices and os.name == "nt" and WIN_OCR_SCRIPT.exists():
        try:
            import pymupdf
        except ImportError:
            print(
                "Note: optional scanned-PDF rasterization requires 'pymupdf' "
                "(AGPLv3 or commercial license); skipping OCR rasterization."
            )
            pymupdf = None  # type: ignore[assignment]
        if pymupdf is not None:
            tmp_dir = Path(tempfile.mkdtemp(prefix="dalila_ocr_"))
            img_dir = tmp_dir / "pages"
            img_dir.mkdir(parents=True, exist_ok=True)
            out_json = tmp_dir / "ocr_results.json"
            try:
                for idx in scanned_indices:
                    rec = pdf_records[idx]
                    doc = pymupdf.open(str(rec["pdf_path"]))
                    is_flagship = rec.get("zone_code") in FLAGSHIP_ZONE_CODES
                    n_pages = len(doc) if (full_pages or is_flagship) else min(len(doc), OCR_MAX_PAGES_PER_PDF)
                    for p in range(n_pages):
                        pix = doc[p].get_pixmap(dpi=OCR_DPI)
                        pix.save(str(img_dir / f"pdf{idx:02d}_p{p + 1:03d}.png"))
                    rec["ocr_pages_processed"] = n_pages
                    doc.close()

                ocr_map = run_windows_ocr_batch(img_dir, out_json)
                for idx in scanned_indices:
                    rec = pdf_records[idx]
                    ocr_pages: list[tuple[int, str]] = []
                    for p in range(1, rec["ocr_pages_processed"] + 1):
                        key = f"pdf{idx:02d}_p{p:03d}.png"
                        ocr_pages.append((p, ocr_map.get(key, "")))
                    rec["pages_text"] = ocr_pages
            finally:
                shutil.rmtree(tmp_dir, ignore_errors=True)

    # Third pass: structure metadata, articles, allowed/forbidden activities
    entries: list[dict[str, Any]] = []
    for rec in pdf_records:
        if "reuse_entry" in rec:
            reused = dict(rec["reuse_entry"])
            tp = int(reused.get("page_count") or 0)
            ip = int(reused.get("ocr_pages_processed") or 0)
            reused.setdefault("pages_indexed", ip)
            reused.setdefault("total_pages", tp)
            reused.setdefault("coverage_pct", round((ip / tp) * 100.0, 1) if tp else 0.0)
            entries.append(reused)
            continue
        pdf_path: Path = rec["pdf_path"]
        meta = parse_filename(pdf_path.name)
        zone_code = meta["zone_code"]
        db_zone = zones_lookup.get(zone_code)
        if not db_zone and zone_code:
            for k, v in zones_lookup.items():
                if zone_code.startswith(k) or k.startswith(zone_code):
                    db_zone = v
                    break

        pages_text: list[tuple[int, str]] = rec["pages_text"]
        full_text = "\n\n".join(t for _, t in pages_text if t.strip())
        alnum_chars = len(re.findall(r"[A-Za-z0-9\u0600-\u06FF]", full_text))

        if rec["error"]:
            status = "error"
        elif rec["is_scanned"] and alnum_chars >= 150:
            status = "ocr_extracted"
        elif rec["is_scanned"]:
            status = "scanned_image_pdf"
        else:
            status = "text_extracted"

        allowed = extract_matching_snippets(pages_text, ALLOWED_PATTERNS)
        forbidden = extract_matching_snippets(pages_text, FORBIDDEN_PATTERNS)
        articles = extract_key_articles(pages_text)
        urban_rules = extract_urban_rules(full_text)

        zone_name_fr = (db_zone or {}).get("zone_libelle_francais") or meta["slug_name"]
        zone_name_ar = (db_zone or {}).get("zone_libelle_arabe") or ""
        total_pages = int(rec["page_count"] or 0)
        pages_indexed = int(rec["ocr_pages_processed"] if rec["is_scanned"] else total_pages)
        coverage_pct = round((pages_indexed / total_pages) * 100.0, 1) if total_pages else 0.0

        entries.append(
            {
                "filename": pdf_path.name,
                "relative_path": f"data/cahier_charges/{pdf_path.name}",
                "source_sha256": hashlib.sha256(pdf_path.read_bytes()).hexdigest(),
                "file_size_bytes": pdf_path.stat().st_size,
                "page_count": total_pages,
                "total_pages": total_pages,
                "ocr_pages_processed": pages_indexed,
                "pages_indexed": pages_indexed,
                "coverage_pct": coverage_pct,
                "zone_code": zone_code,
                "zone_code_db": str(db_zone["code_zone"]) if db_zone else None,
                "zone_name": zone_name_fr,
                "zone_name_ar": zone_name_ar,
                "slug_name": meta["slug_name"],
                "year": meta["year"],
                "gouv_id": (db_zone or {}).get("gouv_id"),
                "prix_unitaire": (db_zone or {}).get("prixunitaire"),
                "dev_regional": (db_zone or {}).get("zone_devReg"),
                "extraction_status": status,
                "extracted_char_count": len(full_text),
                "is_scanned": rec["is_scanned"],
                "error": rec["error"],
                "allowed_activities": allowed,
                "forbidden_activities": forbidden,
                "urban_rules": urban_rules,
                "key_articles": articles,
                "full_text_excerpt": re.sub(r"\s+", " ", full_text)[:3500],
            }
        )

    extracted_count = sum(1 for e in entries if e["extraction_status"] in ("text_extracted", "ocr_extracted"))
    scanned_only_count = sum(1 for e in entries if e["extraction_status"] == "scanned_image_pdf")
    db_matched = sum(1 for e in entries if e["zone_code_db"] is not None)

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_directory": "data/cahier_charges",
        "total_pdfs": len(entries),
        "text_or_ocr_extracted_count": extracted_count,
        "scanned_unextracted_count": scanned_only_count,
        "db_matched_count": db_matched,
        "cahiers": entries,
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


if __name__ == "__main__":
    import sys

    argv = sys.argv[1:]
    ocr_cache: Path | None = None
    if "--ocr-cache" in argv:
        idx_c = argv.index("--ocr-cache")
        if idx_c + 1 < len(argv):
            ocr_cache = Path(argv[idx_c + 1])

    args = set(argv)
    if ocr_cache is not None:
        result = index_all_cahiers(full_pages=True, ocr_cache_dir=ocr_cache)
    elif "--flagship" in args:
        result = index_all_cahiers(only_zone_codes=FLAGSHIP_ZONE_CODES, full_pages=True)
    elif "--all-pages" in args:
        result = index_all_cahiers(full_pages=True)
    else:
        result = index_all_cahiers()
    print(f"\nIndexed {result['total_pdfs']} PDFs -> {OUTPUT_PATH}")
    print(
        f"  Extracted (text/OCR): {result['text_or_ocr_extracted_count']} | "
        f"Unextracted scans: {result['scanned_unextracted_count']} | "
        f"Matched in afi.db: {result['db_matched_count']}"
    )
    print("\n=== Indexed Zone Cahiers ===")
    for item in result["cahiers"]:
        print(
            f"  [{item['zone_code'] or 'N/A':>7}] {item['zone_name']:<30} | "
            f"{item.get('pages_indexed', item['ocr_pages_processed']):>2}/{item['page_count']:>2}p | {item['extraction_status']:<14} | "
            f"chars={item['extracted_char_count']:>5} | "
            f"art={len(item['key_articles']):>2}, allow={len(item['allowed_activities']):>2}, "
            f"forbid={len(item['forbidden_activities']):>2}"
        )
