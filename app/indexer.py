import json
import re
import sys
from pathlib import Path
from typing import List, Dict

import requests
import pandas as pd
from pypdf import PdfReader
import docx


# --------------------
# Config
# --------------------
def is_frozen() -> bool:
    return getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS")


def resource_root() -> Path:
    if is_frozen():
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent.parent


def writable_data_root() -> Path:
    base = Path.home() / "Desktop" / "vaultis"
    base.mkdir(parents=True, exist_ok=True)
    return base


BASE_URL = "http://localhost:11434"
EMBED_MODEL = "nomic-embed-text"

RESOURCE_ROOT = resource_root()
if is_frozen():
    DATA_DIR = writable_data_root() / "data"
else:
    DATA_DIR = RESOURCE_ROOT / "data"
INBOX_DIR = DATA_DIR / "inbox"
INDEX_DIR = DATA_DIR / "index"
INDEX_JSON = INDEX_DIR / "index.json"
EMB_JSON = INDEX_DIR / "embeddings.json"

SUPPORTED_EXTS = {".pdf", ".docx", ".xlsx", ".xls", ".csv", ".txt"}


# --------------------
# Text utils
# --------------------
def normalise_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def chunk_text(text: str, chunk_size: int = 800, overlap: int = 100, max_chunks: int = 40) -> List[str]:
    """
    Memory-safe chunker for 8GB machines.
    Hard-limits total chunks per document.
    """
    text = normalise_whitespace(text)
    if not text:
        return []

    chunks = []
    start = 0
    n = len(text)

    while start < n and len(chunks) < max_chunks:
        end = min(start + chunk_size, n)
        chunks.append(text[start:end])
        start = max(0, end - overlap)

    return chunks


# --------------------
# Ollama embeddings
# --------------------
def ollama_embed(text: str) -> List[float]:
    payload = {"model": EMBED_MODEL, "prompt": text}
    r = requests.post(f"{BASE_URL}/api/embeddings", json=payload, timeout=600)
    r.raise_for_status()
    return r.json()["embedding"]


# --------------------
# Document readers
# --------------------
def read_pdf(path: Path) -> str:
    reader = PdfReader(str(path))
    parts = []
    for page in reader.pages:
        t = page.extract_text() or ""
        if t.strip():
            parts.append(t)
    return "\n".join(parts)


def read_docx(path: Path) -> str:
    d = docx.Document(str(path))
    return "\n".join(p.text for p in d.paragraphs if p.text.strip())


def read_txt(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


def read_csv(path: Path) -> str:
    # MVP: first 200 rows as text
    df = pd.read_csv(path).head(200)
    return df.to_csv(index=False)


def read_excel(path: Path) -> str:
    # MVP: first 3 sheets, first 200 rows each
    xls = pd.ExcelFile(path)
    out = []
    for sheet in xls.sheet_names[:3]:
        df = pd.read_excel(xls, sheet_name=sheet).head(200)
        out.append(f"[Sheet: {sheet}]\n{df.to_csv(index=False)}")
    return "\n\n".join(out)


def extract_text(path: Path) -> str:
    ext = path.suffix.lower()
    if ext == ".pdf":
        return read_pdf(path)
    if ext == ".docx":
        return read_docx(path)
    if ext in {".xlsx", ".xls"}:
        return read_excel(path)
    if ext == ".csv":
        return read_csv(path)
    if ext == ".txt":
        return read_txt(path)
    return ""


# --------------------
# Index build
# --------------------
def build_index() -> None:
    INBOX_DIR.mkdir(parents=True, exist_ok=True)
    INDEX_DIR.mkdir(parents=True, exist_ok=True)

    files = [p for p in INBOX_DIR.rglob("*") if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS]
    files.sort()

    if not files:
        print(f"No documents found in: {INBOX_DIR}")
        print("Drop PDFs/DOCX/XLSX/CSV/TXT into data/inbox and run again.")
        return

    docs: List[Dict] = []
    embs: List[List[float]] = []

    chunk_id = 0
    print(f"Found {len(files)} documents. Indexing locally...")

    for fp in files:
        try:
            text = extract_text(fp)
            chunks = chunk_text(text)

            if not chunks:
                print(f"Skipped (no text): {fp.name}")
                continue

            for c in chunks:
                emb = ollama_embed(c[:800])  # keep embed calls bounded
                docs.append({
                    "chunk_id": chunk_id,
                    "source_file": str(fp.relative_to(INBOX_DIR)),
                    "text": c,
                })
                embs.append(emb)
                chunk_id += 1

            print(f"Indexed: {fp.name} , chunks: {len(chunks)}")

        except Exception as e:
            print(f"Skipped (error): {fp.name} , {e}")

    INDEX_JSON.write_text(json.dumps(docs, indent=2), encoding="utf-8")
    EMB_JSON.write_text(json.dumps(embs, indent=2), encoding="utf-8")

    print("\nIndex build complete.")
    print(f"Chunks saved: {len(docs)}")
    print(f"Index saved to: {INDEX_JSON}")
    print(f"Embeddings saved to: {EMB_JSON}")


def main(argv: "list[str] | None" = None) -> int:
    try:
        build_index()
        return 0
    except Exception as e:
        print(f"Index build failed: {e}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
