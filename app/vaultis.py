import warnings

# Try to silence the LibreSSL/urllib3 noise on some macOS Python builds
warnings.filterwarnings("ignore", message=".*urllib3 v2 only supports OpenSSL.*")
warnings.filterwarnings("ignore", message=".*NotOpenSSLWarning.*")

try:
    from urllib3.exceptions import NotOpenSSLWarning  # type: ignore
    warnings.simplefilter("ignore", NotOpenSSLWarning)
except Exception:
    pass

import argparse
import contextlib
import io
import json
import math
import re
import shutil
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Set, Tuple

import requests

from PySide6.QtCore import Qt, QThread, Signal, QPoint
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QStatusBar,
    QVBoxLayout,
    QWidget,
    QDialog,
    QListWidget,
    QListWidgetItem,
)

# --------------------
# PyInstaller helpers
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

# --------------------
# Config
# --------------------
RESOURCE_ROOT = resource_root()
APP_DIR = RESOURCE_ROOT / "app"
if is_frozen():
    DATA_DIR = writable_data_root() / "data"
else:
    DATA_DIR = RESOURCE_ROOT / "data"
INBOX_DIR = DATA_DIR / "inbox"
INDEX_DIR = DATA_DIR / "index"
INDEX_JSON = INDEX_DIR / "index.json"
EMB_JSON = INDEX_DIR / "embeddings.json"
IGNORE_FILE = DATA_DIR / "ignore.txt"
MEMORY_DIR = DATA_DIR / "memory"
MEMORY_FILE = MEMORY_DIR / "memory.jsonl"

BASE_URL = "http://localhost:11434"
CHAT_MODEL = "gemma3:1b"
EMBED_MODEL = "nomic-embed-text"
BUILD_SIGNATURE = "dev"

SUPPORTED_EXTS = {".pdf", ".docx", ".xlsx", ".xls", ".csv", ".txt"}

# Retrieval tuning
TOP_K = 8
SEARCH_LIMIT = 250
GROUNDED_THRESHOLD = 0.30
DISPLAY_SOURCES_K = 3

EMAIL_RE = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I)
URL_RE = re.compile(r"\b(?:https?://|www\.)[^\s<>\"]+\b", re.I)
UK_PHONE_RE = re.compile(r"\b(?:\+44\s?7\d{3}|\(?07\d{3}\)?)\s?\d{3}\s?\d{3}\b")
CITATION_RE = re.compile(r"\s*\[\d+\]")


# --------------------
# Small helpers
# --------------------
def redact_contacts(text: str) -> str:
    text = EMAIL_RE.sub("[REDACTED_EMAIL]", text or "")
    text = UK_PHONE_RE.sub("[REDACTED_PHONE]", text)
    return text


def clean_line(text: str, max_len: Optional[int] = 120) -> str:
    t = (text or "").replace("\n", " ").strip()
    t = re.sub(r"\s+", " ", t)
    if max_len is None:
        return t
    return t if len(t) <= max_len else t[:max_len] + "..."


def strip_citations(text: str) -> str:
    t = CITATION_RE.sub("", text or "")
    t = re.sub(r"\s{2,}", " ", t)
    return t.strip()


def is_supported_file(path: Path) -> bool:
    return path.is_file() and path.suffix.lower() in SUPPORTED_EXTS


def next_available_path(dest: Path) -> Path:
    if not dest.exists():
        return dest
    stem = dest.stem
    suffix = dest.suffix
    n = 2
    while True:
        candidate = dest.with_name(f"{stem}_{n}{suffix}")
        if not candidate.exists():
            return candidate
        n += 1


def collect_files_from_folder(folder: Path) -> List[Path]:
    out: List[Path] = []
    for p in folder.rglob("*"):
        if is_supported_file(p):
            out.append(p)
    return out


def normalise_user_input(text: str) -> str:
    t = (text or "").strip()
    while True:
        new = re.sub(r"^\s*(?:[•\-\–\*\>]+|\d+\.)\s*", "", t)
        new = new.strip()
        if new == t:
            break
        t = new
    t = re.sub(r"\s+", " ", t).strip()
    return t


def ensure_ignore_file() -> None:
    if IGNORE_FILE.exists():
        return
    default_patterns = [
        "cv",
        "resume",
        "passport",
        "driving",
        "license",
        "bank",
        "statement",
        "payslip",
        "medical",
    ]
    IGNORE_FILE.parent.mkdir(parents=True, exist_ok=True)
    IGNORE_FILE.write_text("\n".join(default_patterns) + "\n", encoding="utf-8")


def load_ignore_patterns() -> List[str]:
    ensure_ignore_file()
    try:
        lines = IGNORE_FILE.read_text(encoding="utf-8").splitlines()
    except Exception:
        return []
    return [ln.strip().lower() for ln in lines if ln.strip()]


def is_ignored_filename(path: Path, patterns: List[str]) -> bool:
    name = path.name.lower()
    return any(p in name for p in patterns)


def ensure_memory_store() -> None:
    MEMORY_DIR.mkdir(parents=True, exist_ok=True)
    if not MEMORY_FILE.exists():
        MEMORY_FILE.write_text("", encoding="utf-8")


def _now_iso() -> str:
    return datetime.utcnow().isoformat() + "Z"


def _new_memory_id() -> str:
    return uuid.uuid4().hex[:8]


def load_memory() -> List[dict]:
    ensure_memory_store()
    out: List[dict] = []
    try:
        for line in MEMORY_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except Exception:
                continue
    except Exception:
        return []
    return out


def write_memory(records: List[dict]) -> None:
    ensure_memory_store()
    with MEMORY_FILE.open("w", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def append_memory_record(record: dict) -> None:
    ensure_memory_store()
    with MEMORY_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def build_memory_record(
    text: str,
    source_type: str,
    source_ref: str,
    confidence: float,
    supersedes: Optional[str] = None,
    pinned: bool = False,
    with_embedding: bool = True,
) -> dict:
    now = _now_iso()
    record = {
        "id": _new_memory_id(),
        "text": text,
        "created_at": now,
        "updated_at": now,
        "source_type": source_type,
        "source_ref": source_ref,
        "status": "active",
        "supersedes": supersedes,
        "confidence": float(confidence),
        "pinned": bool(pinned),
    }
    if with_embedding:
        record["embedding"] = ollama_embed(text)
    return record


def search_memory(query: str, limit: int = 5, embed_available: bool = True) -> List[dict]:
    q = (query or "").strip()
    if not q:
        return []
    records = [r for r in load_memory() if r.get("status") == "active"]
    if not records:
        return []
    if embed_available and all("embedding" in r for r in records):
        q_emb = ollama_embed(q[:1500])
        scored = []
        for r in records:
            emb = r.get("embedding") or []
            if not emb:
                continue
            try:
                score = cosine_sim(q_emb, emb)
                scored.append((score, r))
            except Exception:
                continue
        scored.sort(key=lambda x: x[0], reverse=True)
        return [r for _, r in scored[:limit]]
    query_terms = [t for t in re.findall(r"[a-z0-9']+", q.lower()) if t]
    if not query_terms:
        return records[:limit]
    scored = []
    for r in records:
        text = str(r.get("text", "")).lower()
        score = sum(1 for t in query_terms if t in text)
        if score > 0:
            scored.append((score, r))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [r for _, r in scored[:limit]]


def parse_mode_prefix(text: str) -> Tuple[str, str]:
    """
    Allows user override:
      /doc  ...  -> force grounded mode (documents)
      /chat ...  -> force general chat mode
    Returns: (forced_mode, cleaned_text)
      forced_mode: "auto" | "grounded" | "general"
    """
    t = normalise_user_input(text)
    low = t.lower()
    if low.startswith("/doc "):
        return "grounded", t[5:].strip()
    if low == "/doc":
        return "grounded", ""
    if low.startswith("/chat "):
        return "general", t[6:].strip()
    if low == "/chat":
        return "general", ""
    return "auto", t


def _normalise_query(text: str) -> str:
    t = (text or "").lower()
    t = re.sub(r"[^a-z0-9\s]", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def is_document_navigation_question(text: str) -> bool:
    t = _normalise_query(text)
    if not t:
        return False
    phrases = (
        "where is",
        "where can i find",
        "which file",
        "which document",
        "which file mentions",
        "do i have",
        "show me",
        "find my",
        "locate",
        "in my files",
        "in my documents",
        "in the document",
        "in the documents",
    )
    return any(p in t for p in phrases)


def is_document_question(text: str) -> bool:
    t = _normalise_query(text)
    if not t:
        return False
    if is_document_navigation_question(t):
        return True
    phrases = (
        "summarise the document",
        "summarise this document",
        "summary of the document",
        "key points",
        "main points",
        "what does the document say",
        "what do the documents say",
        "in the document",
        "in my files",
        "in my documents",
        "which file mentions",
        "where can i find",
        "show me",
        "find",
        "locate",
    )
    if any(p in t for p in phrases):
        return True
    tokens = set(t.split())
    return bool(tokens & {"document", "documents", "file", "files", "pdf", "doc"})


def is_user_specific_question(text: str) -> bool:
    t = _normalise_query(text)
    if not t:
        return False
    phrases = (
        "what's my name",
        "what is my name",
        "who am i",
        "what am i building",
        "what are we building",
        "what have we built",
        "what did we build",
        "what am i working on",
        "what are we working on",
        "where do i work",
        "what's my job",
        "what is my job",
        "what's my role",
        "what is my role",
        "my company",
    )
    return any(p in t for p in phrases)


def is_identity_question(text: str) -> bool:
    t = _normalise_query(text)
    if not t:
        return False
    phrases = (
        "who am i",
        "what is my name",
        "what's my name",
        "my name",
        "what am i called",
    )
    return any(p in t for p in phrases)


def extract_identity_from_text(text: str) -> Optional[str]:
    t = _normalise_query(text)
    if not t:
        return None
    patterns = (
        r"\bmy name is\s+([a-z][a-z\s'\-]{1,40})",
        r"\b(?:that\s+)?i am\s+([a-z][a-z\s'\-]{1,40})",
        r"\b(?:that\s+)?i m\s+([a-z][a-z\s'\-]{1,40})",
        r"\b(?:that\s+)?im\s+([a-z][a-z\s'\-]{1,40})",
    )
    for pat in patterns:
        m = re.search(pat, t)
        if m:
            name = m.group(1).strip()
            name = re.sub(r"\b(?:and|but|because|so)\b.*$", "", name).strip()
            if not name:
                continue
            return " ".join(part.capitalize() for part in name.split())
    return None


# Regression checks (manual):
# - After "/remember that i am ray", "who am i?" returns Ray.
# - After "/forget my name", "who am i?" says it is not stored.
# - Identity questions never guess a random name.


def answer_addresses_question(question: str, answer: str) -> bool:
    q = (question or "").strip().lower()
    a = (answer or "").strip().lower()
    if not q or not a:
        return False
    tokens = re.findall(r"[a-z0-9']+", q)
    stop = {
        "the", "a", "an", "is", "are", "was", "were", "i", "you", "my", "your",
        "me", "to", "of", "and", "or", "in", "on", "at", "for", "with", "about",
        "do", "does", "did", "have", "has", "can", "could", "should", "would",
        "please", "find", "show", "where", "which", "what", "who", "when", "why",
        "how", "my", "our", "their",
    }
    keywords = [t for t in tokens if len(t) >= 4 and t not in stop]
    if not keywords:
        return True
    return any(k in a for k in keywords)


def _keyword_overlap(question: str, text: str) -> bool:
    q_tokens = re.findall(r"[a-z0-9']+", _normalise_query(question))
    t_tokens = re.findall(r"[a-z0-9']+", _normalise_query(text))
    if not q_tokens or not t_tokens:
        return False
    stop = {
        "the", "a", "an", "is", "are", "was", "were", "i", "you", "my", "your",
        "me", "to", "of", "and", "or", "in", "on", "at", "for", "with", "about",
        "do", "does", "did", "have", "has", "can", "could", "should", "would",
        "please", "find", "show", "where", "which", "what", "who", "when", "why",
        "how", "our", "their",
    }
    q_keywords = {t for t in q_tokens if len(t) >= 4 and t not in stop}
    t_keywords = {t for t in t_tokens if len(t) >= 4 and t not in stop}
    return bool(q_keywords & t_keywords)


def is_smalltalk(text: str) -> bool:
    t = _normalise_query(text)
    if not t:
        return False
    if is_document_question(t):
        return False
    phrases = (
        "hello",
        "hi",
        "hey",
        "good morning",
        "good afternoon",
        "good evening",
        "how are you",
        "thanks",
        "thank you",
        "cheers",
    )
    if any(p == t or p in t for p in phrases):
        return True
    return len(t.split()) <= 2


def is_contact_request(text: str) -> bool:
    t = _normalise_query(text)
    if not t:
        return False
    phrases = (
        "email",
        "email address",
        "contact email",
        "website",
        "web link",
        "url",
        "link",
    )
    return any(p in t for p in phrases)


def _extract_contacts_from_hits(hits: List[Tuple[float, int]], docs: List[dict]) -> Tuple[List[str], List[str]]:
    emails: List[str] = []
    urls: List[str] = []
    for _, idx in hits[:TOP_K]:
        text = str(docs[idx].get("text", ""))
        emails.extend(EMAIL_RE.findall(text))
        urls.extend(URL_RE.findall(text))
    dedup_emails = list(dict.fromkeys(emails))
    dedup_urls = list(dict.fromkeys(urls))
    return dedup_emails, dedup_urls


def build_source_lines(
    hits: List[Tuple[float, int]],
    docs: List[dict],
    privacy_on: bool,
    limit: Optional[int] = None,
) -> List[str]:
    lines: List[str] = []
    limited_hits = hits[:limit] if limit is not None else hits
    for i, (_, idx) in enumerate(limited_hits, start=1):
        d = docs[idx]
        file_name = d.get("source_file", "unknown")
        preview = clean_line(d.get("text", ""), None)
        if privacy_on:
            preview = redact_contacts(preview)
        lines.append(f"[{i}] {file_name} , {preview}")
    return lines


# --------------------
# Ollama helpers
# --------------------
def ollama_healthcheck(timeout: float = 2.0) -> Tuple[bool, Set[str], str]:
    try:
        r = requests.get(f"{BASE_URL}/api/tags", timeout=timeout)
        r.raise_for_status()
        data = r.json()
        if isinstance(data, dict):
            models_list = data.get("models") or data.get("tags") or []
        elif isinstance(data, list):
            models_list = data
        else:
            models_list = []
        models = set()
        for m in models_list:
            if isinstance(m, dict):
                name = m.get("name") or m.get("model") or ""
            else:
                name = str(m)
            if name:
                models.add(name)
        return True, models, ""
    except Exception as e:
        return False, set(), str(e)

def expand_model_names(installed_models: Set[str]) -> Set[str]:
    expanded = set(installed_models)
    for name in list(installed_models):
        if ":" in name:
            base = name.split(":", 1)[0].strip()
            if base:
                expanded.add(base)
    return expanded

def ensure_models_present(
    required_models: List[str],
    installed_models: Set[str],
    expanded_models: Optional[Set[str]] = None,
) -> List[str]:
    expanded = expanded_models if expanded_models is not None else expand_model_names(installed_models)
    missing = []
    for m in required_models:
        if ":" in m:
            if m not in installed_models:
                missing.append(m)
        else:
            if m not in expanded:
                missing.append(m)
    return missing


def ollama_embed(text: str) -> List[float]:
    payload = {"model": EMBED_MODEL, "prompt": (text or "")[:1500]}
    r = requests.post(f"{BASE_URL}/api/embeddings", json=payload, timeout=600)
    r.raise_for_status()
    return r.json()["embedding"]


def ollama_chat(prompt: str) -> str:
    payload = {"model": CHAT_MODEL, "prompt": prompt, "stream": False}
    r = requests.post(f"{BASE_URL}/api/generate", json=payload, timeout=600)
    r.raise_for_status()
    return (r.json().get("response") or "").strip()


# --------------------
# Vector math
# --------------------
def dot(a, b) -> float:
    return float(sum(x * y for x, y in zip(a, b)))


def norm(a) -> float:
    return math.sqrt(sum(x * x for x in a)) or 1.0


def cosine_sim(a, b) -> float:
    return dot(a, b) / (norm(a) * norm(b))


# --------------------
# Index loading
# --------------------
def load_index() -> Tuple[List[dict], List[List[float]]]:
    if not INDEX_JSON.exists() or not EMB_JSON.exists():
        raise FileNotFoundError(
            "Missing index files.\n"
            f"Expected:\n- {INDEX_JSON}\n- {EMB_JSON}\n\n"
            "Run:\n  python app/indexer.py\n"
            "after placing documents into:\n  data/inbox/"
        )
    docs = json.loads(INDEX_JSON.read_text(encoding="utf-8"))
    embs = json.loads(EMB_JSON.read_text(encoding="utf-8"))
    if len(docs) != len(embs):
        raise ValueError("Index and embeddings length mismatch.")
    return docs, embs


# --------------------
# Retrieval & prompts
# --------------------
def search_top_chunks(
    docs: List[dict],
    embs: List[List[float]],
    query: str,
    limit: int = SEARCH_LIMIT,
) -> List[Tuple[float, int]]:
    q = (query or "").strip()
    if not q:
        return []
    q_emb = ollama_embed(q[:1500])
    scored: List[Tuple[float, int]] = []
    for i, emb in enumerate(embs):
        try:
            s = cosine_sim(q_emb, emb)
            scored.append((s, i))
        except Exception:
            continue
    scored.sort(reverse=True, key=lambda x: x[0])
    return scored[:limit]


def build_grounded_prompt(
    question: str,
    hits: List[Tuple[float, int]],
    docs: List[dict],
    privacy_on: bool,
    memories: Optional[List[dict]] = None,
) -> Tuple[str, List[str]]:
    blocks: List[str] = []
    cite_lines: List[str] = build_source_lines(hits, docs, privacy_on)

    top = hits[:DISPLAY_SOURCES_K]
    for i, (_, idx) in enumerate(top, start=1):
        d = docs[idx]
        file_name = d.get("source_file", "unknown")
        text = d.get("text", "")
        if privacy_on:
            text = redact_contacts(text)

        blocks.append(f"[Source {i}] File: {file_name}\nText: {text}")

    privacy_rule = (
        "Do NOT output emails, phone numbers, or addresses. Redact if present.\n"
        if privacy_on
        else "You may include relevant specifics from the sources.\n"
    )

    memory_block = ""
    if memories:
        lines = []
        for i, m in enumerate(memories, start=1):
            text = m.get("text", "")
            if privacy_on:
                text = redact_contacts(text)
            src = m.get("source_ref", "memory")
            lines.append(f"- {text} (source: {src})")
        memory_block = "Memory context:\n" + "\n".join(lines) + "\n\n"

    prompt = (
        "You are Vaultis, a local-first assistant.\n"
        "Use British English spelling and grammar.\n"
        "Answer using ONLY the sources provided.\n"
        + privacy_rule
        + "Avoid long quotes, summarise instead.\n"
        "If the answer is not in the sources, say: \"I do not have enough information in the indexed documents.\"\n\n"
        + memory_block
        + "\n\n".join(blocks)
        + "\n\n"
        f"Question: {question}\n\n"
        "Return:\n"
        "1) Answer (short, direct)\n"
        "2) Citations such as [1] [2], etc.\n"
    )
    return prompt, cite_lines


def build_chat_prompt(user_text: str, memories: Optional[List[dict]] = None) -> str:
    memory_block = ""
    if memories:
        lines = []
        for i, m in enumerate(memories, start=1):
            text = m.get("text", "")
            src = m.get("source_ref", "memory")
            lines.append(f"- {text} (source: {src})")
        memory_block = "Memory context:\n" + "\n".join(lines) + "\n\n"
    return (
        "You are Vaultis, a local-first assistant.\n"
        "Use British English spelling and grammar.\n"
        "This is general chat. Do not include citations or bracketed numbers like [1].\n"
        "If you do not know the answer or do not have context, say so directly.\n"
        "Do not invent project details or user facts.\n"
        "Do not invent product features or system behaviour.\n"
        "If a question refers to the document or the user's files, say you can only answer that once documents are indexed.\n"
        "Keep the tone concise, professional, and friendly. Prefer short, direct answers and avoid speculation.\n\n"
        + memory_block +
        f"User: {user_text}\nAssistant:"
    )


def answer_query(
    user_text: str,
    docs: List[dict],
    embs: List[List[float]],
    privacy_on: bool,
    forced_mode: str = "auto",
    embed_available: bool = True,
) -> Tuple[str, str, List[str], float]:
    mode = "general"
    sources: List[str] = []
    confidence = 0.0

    cleaned = (user_text or "").strip()
    cleaned = normalise_user_input(cleaned)
    if not cleaned:
        if forced_mode == "grounded":
            return "general", "Please type your question after /doc.", [], 0.0
        if forced_mode == "general":
            return "general", "Please type your message after /chat.", [], 0.0
        return "general", "Please type a message.", [], 0.0

    memories = search_memory(cleaned, limit=5, embed_available=embed_available)
    active_memory_count = sum(1 for r in load_memory() if r.get("status") == "active")

    has_index_files = bool(docs and embs)
    has_index = has_index_files and embed_available
    doc_intent = is_document_question(cleaned)
    contact_request = is_contact_request(cleaned)

    if forced_mode == "auto" and is_smalltalk(cleaned):
        prompt = build_chat_prompt(cleaned, memories=memories)
        reply = ollama_chat(prompt)
        if privacy_on:
            reply = redact_contacts(reply)
        reply = strip_citations(reply)
        return "general", reply, [], 0.0

    if is_user_specific_question(cleaned):
        if is_identity_question(cleaned):
            active = [r for r in load_memory() if r.get("status") == "active"]
            identity_matches: List[Tuple[float, dict]] = []
            for r in active:
                identity = extract_identity_from_text(str(r.get("text", "")))
                if identity:
                    identity_matches.append((float(r.get("confidence", 0.0)), r))
            if identity_matches:
                identity_matches.sort(key=lambda x: x[0], reverse=True)
                best_identity = extract_identity_from_text(str(identity_matches[0][1].get("text", ""))) or ""
                reply = best_identity
                return "general", reply, [], 0.0
            if active_memory_count:
                return (
                    "general",
                    "I do not have your name stored. Use /remember My name is ...",
                    [],
                    0.0,
                )
            return (
                "general",
                "I do not know yet. Use /remember My name is ...",
                [],
                0.0,
            )
        if memories:
            best_text = ""
            for m in memories:
                candidate = str(m.get("text", "")).strip()
                if not candidate:
                    continue
                if answer_addresses_question(cleaned, candidate) and _keyword_overlap(cleaned, candidate):
                    best_text = candidate
                    break
            if best_text:
                reply = redact_contacts(best_text) if privacy_on else best_text
                return "general", reply, [], 0.0
            return (
                "general",
                "I do not know yet. If you want me to remember that, use /remember ...",
                [],
                0.0,
            )

    if forced_mode == "general":
        if is_user_specific_question(cleaned) and not memories:
            if active_memory_count:
                return (
                    "general",
                    "I do not have that information stored any more. If you want, use /remember to store it again.",
                    [],
                    0.0,
                )
            return (
                "general",
                "I do not know yet. Use /remember to store it, or add documents with +.",
                [],
                0.0,
            )
        prompt = build_chat_prompt(cleaned, memories=memories)
        reply = ollama_chat(prompt)
        if privacy_on:
            reply = redact_contacts(reply)
        reply = strip_citations(reply)
        return "general", reply, [], 0.0

    if forced_mode == "grounded" and not has_index:
        return (
            "general",
            "Document features are not available yet. Add documents and install the embedding model.",
            [],
            0.0,
        )

    hits: List[Tuple[float, int]] = []
    if has_index:
        try:
            hits = search_top_chunks(docs, embs, cleaned, limit=SEARCH_LIMIT)
            confidence = hits[0][0] if hits else 0.0
        except Exception:
            hits = []
            confidence = 0.0

    if contact_request and (doc_intent or "document" in _normalise_query(cleaned) or "pdf" in _normalise_query(cleaned)):
        if not has_index:
            return (
                "general",
                "Document features are not available yet. Add documents and install the embedding model.",
                [],
                0.0,
            )
        if privacy_on:
            return (
                "general",
                "Privacy mode is on, so I will not display emails or phone numbers.",
                [],
                0.0,
            )
        if not hits or confidence < GROUNDED_THRESHOLD:
            return (
                "general",
                "I could not find that in your indexed documents.",
                [],
                confidence,
            )
        emails, urls = _extract_contacts_from_hits(hits, docs)
        if not emails and not urls:
            return (
                "general",
                "I could not find that in your indexed documents.",
                [],
                confidence,
            )
        parts = []
        if emails:
            parts.append("Email address: " + ", ".join(emails))
        if urls:
            parts.append("Website: " + ", ".join(urls))
        return "grounded", "\n".join(parts), build_source_lines(hits, docs, privacy_on), confidence

    if forced_mode == "auto" and doc_intent:
        if not has_index:
            return (
                "general",
                "Document features are not available yet. Add documents and install the embedding model.",
                [],
                0.0,
            )
        if not hits or confidence < GROUNDED_THRESHOLD:
            return (
                "general",
                "I could not find that in your indexed documents.",
                [],
                confidence,
            )

    if forced_mode == "auto" and hits:
        top_idx = hits[0][1]
        top_name = str(docs[top_idx].get("source_file", "")).lower()
        if ("cv" in top_name or "resume" in top_name) and (
            "cv" not in cleaned.lower() and "resume" not in cleaned.lower()
        ):
            hits = []
            confidence = 0.0

    if forced_mode == "grounded":
        if not hits:
            return (
                "general",
                "I could not find that in your indexed documents.",
                [],
                confidence,
            )
        mode = "grounded"
        prompt, sources = build_grounded_prompt(cleaned, hits, docs, privacy_on, memories=memories)
        reply = ollama_chat(prompt)
    elif hits and confidence >= GROUNDED_THRESHOLD:
        mode = "grounded"
        prompt, sources = build_grounded_prompt(cleaned, hits, docs, privacy_on, memories=memories)
        reply = ollama_chat(prompt)
    else:
        if is_user_specific_question(cleaned) and not memories:
            if active_memory_count:
                return (
                    "general",
                    "I do not have that information stored any more. If you want, use /remember to store it again.",
                    [],
                    0.0,
                )
            return (
                "general",
                "I do not know yet. Use /remember to store it, or add documents with +.",
                [],
                0.0,
            )
        prompt = build_chat_prompt(cleaned, memories=memories)
        reply = ollama_chat(prompt)

    if mode == "grounded" and forced_mode == "auto":
        if not answer_addresses_question(cleaned, reply):
            prompt = build_chat_prompt(cleaned, memories=memories)
            reply = ollama_chat(prompt)
            if privacy_on:
                reply = redact_contacts(reply)
            reply = strip_citations(reply)
            return "general", reply, [], 0.0

    if privacy_on:
        reply = redact_contacts(reply)

    if mode == "general":
        reply = strip_citations(reply)

    return mode, reply, sources, confidence


# --------------------
# Background workers
# --------------------
class IndexerWorker(QThread):
    finished = Signal(int, str, str)
    failed = Signal(str)

    def __init__(self, indexer_path: Path, cwd: Path):
        super().__init__()
        self.indexer_path = indexer_path
        self.cwd = cwd

    def run(self) -> None:
        try:
            if getattr(self, "indexer_path", None):
                try:
                    path_dir = str(Path(self.indexer_path).parent)
                    if path_dir not in sys.path:
                        sys.path.insert(0, path_dir)
                except Exception:
                    pass
            try:
                from app import indexer
            except Exception:
                import indexer  # type: ignore
            stdout_buf = io.StringIO()
            stderr_buf = io.StringIO()
            with contextlib.redirect_stdout(stdout_buf), contextlib.redirect_stderr(stderr_buf):
                try:
                    rc = indexer.main(None)
                    if rc is None:
                        rc = 0
                except Exception as e:
                    stderr_buf.write(str(e))
                    rc = 1
            self.finished.emit(int(rc), stdout_buf.getvalue(), stderr_buf.getvalue())
        except Exception as e:
            self.failed.emit(str(e))


class ChatWorker(QThread):
    finished = Signal(str, str, list, float)
    failed = Signal(str)

    def __init__(self, user_text: str, docs: List[dict], embs: List[List[float]], privacy_on: bool):
        super().__init__()
        self.user_text = user_text
        self.docs = docs
        self.embs = embs
        self.privacy_on = privacy_on
        self.embed_available = True

    def run(self) -> None:
        try:
            forced_mode, cleaned = parse_mode_prefix(self.user_text)
            mode, reply, sources, confidence = answer_query(
                cleaned,
                self.docs,
                self.embs,
                self.privacy_on,
                forced_mode=forced_mode,
                embed_available=self.embed_available,
            )
            self.finished.emit(mode, reply, sources, confidence)
        except Exception as e:
            self.failed.emit(str(e))


# --------------------
# UI
# --------------------
class VaultisUI(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Vaultis")
        self.resize(1040, 720)

        self.docs: List[dict] = []
        self.embs: List[List[float]] = []
        self.indexer: Optional[IndexerWorker] = None
        self.chat_worker: Optional[ChatWorker] = None
        self.chat_available = False
        self.embed_available = False
        self._embed_notice_shown = False
        self._last_sources: List[str] = []

        self._build_ui()
        self._wire()
        self._ensure_folders()
        self._try_load_index()
        ensure_ignore_file()
        ensure_memory_store()

        self._append_assistant(
            "Ready. Click + to add documents or a folder.\n"
            "Tip: use /doc to force document answers, /chat to force general chat."
        )
        self._append_assistant(f"Build: {BUILD_SIGNATURE}")
        self._check_ollama(on_startup=True)

    def _build_ui(self) -> None:
        root = QWidget()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(18, 14, 18, 12)
        outer.setSpacing(10)

        top = QHBoxLayout()
        title = QLabel("Vaultis")
        title.setStyleSheet("font-size: 22px; font-weight: 700;")
        top.addWidget(title)
        top.addStretch(1)

        self.privacy_cb = QCheckBox("Privacy mode (hide emails/phone numbers)")
        self.privacy_cb.setChecked(True)
        top.addWidget(self.privacy_cb)
        outer.addLayout(top)

        self.chat = QPlainTextEdit()
        self.chat.setReadOnly(True)
        self.chat.setObjectName("chat")
        self.chat.setPlaceholderText("Ask a question or add documents with +")
        outer.addWidget(self.chat, 1)

        bottom = QHBoxLayout()
        self.add_btn = QPushButton("+")
        self.add_btn.setObjectName("addButton")
        self.add_btn.setToolTip("Add files or a folder")
        self.input = QLineEdit()
        self.input.setPlaceholderText("Type a message...")
        self.send_btn = QPushButton("Send")
        self.send_btn.setObjectName("sendButton")

        bottom.addWidget(self.add_btn)
        bottom.addWidget(self.input, 1)
        bottom.addWidget(self.send_btn)
        outer.addLayout(bottom)

        status = QStatusBar()
        self.setStatusBar(status)
        self._status("Idle.")

        self._apply_style()
        self._build_add_menu()

    def _apply_style(self) -> None:
        self.setStyleSheet(
            """
            QMainWindow { background: #0f0f0f; }
            QLabel { color: #e6e6e6; }
            QPlainTextEdit#chat {
                background: #151515;
                color: #e6e6e6;
                border: 1px solid #242424;
                border-bottom: 1px solid #2f2f2f;
                border-radius: 10px;
                padding: 10px;
                font-size: 14px;
                margin-bottom: 6px;
            }
            QLineEdit {
                background: #1b1b1b;
                color: #e6e6e6;
                border: 1px solid #2a2a2a;
                border-radius: 10px;
                padding: 8px 10px;
                font-size: 13px;
            }
            QPushButton {
                background: #1f1f1f;
                color: #e6e6e6;
                border: 1px solid #2b2b2b;
                border-radius: 10px;
                padding: 6px 12px;
            }
            QPushButton:hover {
                background: #2a2a2a;
            }
            QPushButton:pressed {
                background: #171717;
            }
            QPushButton#sendButton {
                background: #2b2b2b;
                color: #ffffff;
                border: 1px solid #3a3a3a;
                font-weight: 600;
            }
            QPushButton#sendButton:hover {
                background: #3a3a3a;
            }
            QPushButton#addButton {
                min-width: 30px;
                max-width: 30px;
                min-height: 30px;
                max-height: 30px;
                padding: 6px 0;
                font-weight: 700;
            }
            QCheckBox { color: #d8d8d8; }
            QStatusBar {
                color: #a0a0a0;
                background: #0f0f0f;
                border-top: 1px solid #1f1f1f;
            }
            QScrollBar:vertical {
                background: #151515;
                width: 10px;
                margin: 2px 2px 2px 2px;
            }
            QScrollBar::handle:vertical {
                background: #3a3a3a;
                min-height: 20px;
                border-radius: 4px;
            }
            QScrollBar::handle:vertical:hover {
                background: #4a4a4a;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0px;
            }
            QScrollBar:horizontal {
                background: #151515;
                height: 10px;
                margin: 2px 2px 2px 2px;
            }
            QScrollBar::handle:horizontal {
                background: #3a3a3a;
                min-width: 20px;
                border-radius: 4px;
            }
            QScrollBar::handle:horizontal:hover {
                background: #4a4a4a;
            }
            QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
                width: 0px;
            }
            QMenu {
                background: #1b1b1b;
                color: #e6e6e6;
                border: 1px solid #2b2b2b;
            }
            QMenu::item:selected {
                background: #2a2a2a;
            }
            """
        )

    def _build_add_menu(self) -> None:
        menu = QMenu(self)
        add_files = menu.addAction("Add files...")
        add_files_override = menu.addAction("Add files (override ignore)...")
        add_folder = menu.addAction("Add folder...")
        add_folder_override = menu.addAction("Add folder (override ignore)...")
        menu.addSeparator()
        manage_library = menu.addAction("Manage library...")
        view_memory = menu.addAction("View memory")
        clear_memory = menu.addAction("Clear memory")
        rebuild_index = menu.addAction("Rebuild index")
        clear_and_rebuild = menu.addAction("Clear library and rebuild index")
        add_files.triggered.connect(self._add_files)
        add_files_override.triggered.connect(lambda: self._add_files(override_ignore=True))
        add_folder.triggered.connect(self._add_folder)
        add_folder_override.triggered.connect(lambda: self._add_folder(override_ignore=True))
        manage_library.triggered.connect(self._manage_library)
        view_memory.triggered.connect(self._print_memory_list)
        clear_memory.triggered.connect(self._clear_memory)
        rebuild_index.triggered.connect(self._rebuild_index)
        clear_and_rebuild.triggered.connect(self._clear_library_and_rebuild)
        self.add_menu = menu
        self.add_files_action = add_files
        self.add_files_override_action = add_files_override
        self.add_folder_action = add_folder
        self.add_folder_override_action = add_folder_override
        self.rebuild_index_action = rebuild_index
        self.clear_and_rebuild_action = clear_and_rebuild

    def _wire(self) -> None:
        self.send_btn.clicked.connect(self._send)
        self.input.returnPressed.connect(self._send)
        self.add_btn.clicked.connect(self._show_add_menu)

    def _show_add_menu(self) -> None:
        if not hasattr(self, "add_menu") or self.add_menu is None:
            return
        pos = self.add_btn.mapToGlobal(QPoint(0, self.add_btn.height()))
        self.add_menu.popup(pos)

    def _set_document_features_enabled(self, enabled: bool) -> None:
        for action in (
            getattr(self, "rebuild_index_action", None),
            getattr(self, "clear_and_rebuild_action", None),
        ):
            if action is not None:
                action.setEnabled(enabled)

    def _check_ollama(self, on_startup: bool = False) -> bool:
        ok, installed, _ = ollama_healthcheck()
        if not ok:
            self.chat_available = False
            self.embed_available = False
            self.send_btn.setEnabled(False)
            self._set_document_features_enabled(False)
            self._append_assistant(
                "Ollama is not running on this Mac yet. Install Ollama, open it, then pull the local models you need."
            )
            return False

        expanded = expand_model_names(installed)
        if on_startup and QApplication.keyboardModifiers() & Qt.AltModifier:
            installed_nomic = "yes" if EMBED_MODEL in expanded else "no"
            self._append_assistant(
                f"Debug: DATA_DIR={DATA_DIR}, EMBED_MODEL={EMBED_MODEL}, installed_nomic={installed_nomic}"
            )
        chat_missing = ensure_models_present([CHAT_MODEL], installed, expanded)
        embed_missing = ensure_models_present([EMBED_MODEL], installed, expanded)

        if chat_missing:
            self.chat_available = False
            self.send_btn.setEnabled(False)
            self._append_assistant(
                "Chat is unavailable because the local chat model is not installed. Please install it in Ollama."
            )
            return False

        self.chat_available = True
        self.send_btn.setEnabled(True)
        self.embed_available = not bool(embed_missing)
        self._set_document_features_enabled(False)

        if embed_missing and not self._embed_notice_shown:
            self._append_assistant(
                "Document features are currently disabled because the embedding model is not installed: nomic-embed-text.\n"
                "Chat will still work.\n"
                "To enable document search and citations, run:\n"
                "ollama pull nomic-embed-text\n"
                "or\n"
                "ollama pull nomic-embed-text:latest"
            )
            self._embed_notice_shown = True
        if self.embed_available:
            self._set_document_features_enabled(True)
        return True

    def _data_dir_label(self) -> str:
        home = str(Path.home())
        path = str(DATA_DIR)
        if path.startswith(home):
            return "~" + path[len(home):]
        return path

    def _status(self, text: str) -> None:
        self.statusBar().showMessage(text)

    def _append_line(self, text: str) -> None:
        self.chat.appendPlainText(text)
        bar = self.chat.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _append_user(self, text: str) -> None:
        self._append_line(f"You: {text}")

    def _append_assistant(self, text: str, sources: Optional[List[str]] = None) -> None:
        self._append_line(f"Vaultis: {text}")
        if sources:
            self._append_line("Sources:")
            for line in sources[:DISPLAY_SOURCES_K]:
                self._append_line(f"  {line}")
            if len(sources) > DISPLAY_SOURCES_K:
                remaining = len(sources) - DISPLAY_SOURCES_K
                self._append_line(f"  (+{remaining} more, type /sources to view all)")
        self._append_line("")

    def _ensure_folders(self) -> None:
        INBOX_DIR.mkdir(parents=True, exist_ok=True)
        INDEX_DIR.mkdir(parents=True, exist_ok=True)

    def _try_load_index(self) -> None:
        try:
            self.docs, self.embs = load_index()
            self._status(f"Index loaded. {len(self.docs)} sections available. Data: {self._data_dir_label()}")
        except Exception:
            self.docs, self.embs = [], []
            self._status(f"No index yet. Add documents and Vaultis will build it. Data: {self._data_dir_label()}")

    def _add_files(self, override_ignore: bool = False) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Add documents",
            str(RESOURCE_ROOT),
            "Documents (*.pdf *.docx *.xlsx *.xls *.csv *.txt);;All files (*.*)",
        )
        if not files:
            return

        if not override_ignore and QApplication.keyboardModifiers() & Qt.AltModifier:
            override_ignore = True
        patterns = [] if override_ignore else load_ignore_patterns()
        paths = [Path(p) for p in files if is_supported_file(Path(p))]
        if patterns:
            skipped = [p for p in paths if is_ignored_filename(p, patterns)]
            paths = [p for p in paths if p not in skipped]
            if skipped:
                names = ", ".join(p.name for p in skipped[:5])
                more = f" and {len(skipped) - 5} more" if len(skipped) > 5 else ""
                self._append_assistant(
                    f"Skipped {len(skipped)} file(s) due to privacy rules: {names}{more}."
                )
        copied = self._copy_into_inbox(paths)
        if copied:
            if self.embed_available:
                self._append_assistant(f"Added {copied} document(s). Indexing in the background...")
                self._start_indexing()
            else:
                self._append_assistant(
                    f"Added {copied} document(s). Indexing will run once the embedding model is installed."
                )
        else:
            self._status("No supported files were added.")

    def _add_folder(self, override_ignore: bool = False) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Add a folder", str(RESOURCE_ROOT))
        if not folder:
            return

        if not override_ignore and QApplication.keyboardModifiers() & Qt.AltModifier:
            override_ignore = True
        patterns = [] if override_ignore else load_ignore_patterns()
        paths = collect_files_from_folder(Path(folder))
        if patterns:
            skipped = [p for p in paths if is_ignored_filename(p, patterns)]
            paths = [p for p in paths if p not in skipped]
            if skipped:
                names = ", ".join(p.name for p in skipped[:5])
                more = f" and {len(skipped) - 5} more" if len(skipped) > 5 else ""
                self._append_assistant(
                    f"Skipped {len(skipped)} file(s) due to privacy rules: {names}{more}."
                )
        copied = self._copy_into_inbox(paths)
        if copied:
            if self.embed_available:
                self._append_assistant(f"Added {copied} document(s) from folder. Indexing in the background...")
                self._start_indexing()
            else:
                self._append_assistant(
                    f"Added {copied} document(s) from folder. Indexing will run once the embedding model is installed."
                )
        else:
            self._status("No supported files found in that folder.")

    def _copy_into_inbox(self, paths: List[Path]) -> int:
        INBOX_DIR.mkdir(parents=True, exist_ok=True)
        copied = 0
        for src in paths:
            if not is_supported_file(src):
                continue
            dest = next_available_path(INBOX_DIR / src.name)
            try:
                shutil.copy2(src, dest)
                copied += 1
            except Exception:
                continue
        return copied

    def _print_memory_list(self) -> None:
        records = [r for r in load_memory() if r.get("status") == "active"]
        if not records:
            self._append_assistant("There is no stored memory yet.")
            return
        self._append_assistant("Memory items:")
        for r in records[:50]:
            text = clean_line(r.get("text", ""), 90)
            self._append_line(f"- {r.get('id')} , {text}")
        self._append_line("")

    def _clear_memory(self) -> None:
        confirm = QMessageBox.question(
            self,
            "Clear memory",
            "This will delete all stored memory. Continue?",
            QMessageBox.Yes | QMessageBox.No,
        )
        if confirm != QMessageBox.Yes:
            return
        if MEMORY_DIR.exists():
            for p in MEMORY_DIR.rglob("*"):
                if p.is_file():
                    try:
                        p.unlink(missing_ok=True)
                    except Exception:
                        continue
        ensure_memory_store()
        self._append_assistant("Memory cleared.")

    def _manage_library(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("Manage library")
        layout = QVBoxLayout(dlg)
        info = QLabel("Select documents to delete from the library.")
        layout.addWidget(info)
        list_widget = QListWidget()
        layout.addWidget(list_widget, 1)
        delete_btn = QPushButton("Delete selected")
        layout.addWidget(delete_btn)

        files = [p for p in INBOX_DIR.rglob("*") if is_supported_file(p)]
        files.sort()
        for p in files:
            item = QListWidgetItem(p.name)
            item.setCheckState(Qt.Unchecked)
            item.setData(Qt.UserRole, str(p))
            list_widget.addItem(item)

        def on_delete() -> None:
            to_delete = []
            for i in range(list_widget.count()):
                item = list_widget.item(i)
                if item.checkState() == Qt.Checked:
                    to_delete.append(Path(item.data(Qt.UserRole)))
            if not to_delete:
                QMessageBox.information(dlg, "Manage library", "No documents selected.")
                return
            confirm = QMessageBox.question(
                dlg,
                "Confirm deletion",
                f"Delete {len(to_delete)} document(s) from the library?",
                QMessageBox.Yes | QMessageBox.No,
            )
            if confirm != QMessageBox.Yes:
                return
            deleted = 0
            for p in to_delete:
                try:
                    p.unlink(missing_ok=True)
                    deleted += 1
                except Exception:
                    continue
            self._append_assistant(f"Deleted {deleted} document(s) from the library.")
            dlg.accept()

        delete_btn.clicked.connect(on_delete)
        dlg.exec()

    def _clear_library_and_rebuild(self) -> None:
        confirm = QMessageBox.question(
            self,
            "Clear library",
            "This will delete all documents in the library and rebuild the index. Continue?",
            QMessageBox.Yes | QMessageBox.No,
        )
        if confirm != QMessageBox.Yes:
            return
        deleted = 0
        for p in INBOX_DIR.rglob("*"):
            if is_supported_file(p):
                try:
                    p.unlink(missing_ok=True)
                    deleted += 1
                except Exception:
                    continue
        if INDEX_JSON.exists():
            INDEX_JSON.unlink(missing_ok=True)
        if EMB_JSON.exists():
            EMB_JSON.unlink(missing_ok=True)
        self._append_assistant(f"Cleared {deleted} document(s). Rebuilding the index.")
        self._start_indexing()

    def _rebuild_index(self) -> None:
        if INDEX_JSON.exists():
            INDEX_JSON.unlink(missing_ok=True)
        if EMB_JSON.exists():
            EMB_JSON.unlink(missing_ok=True)
        self._append_assistant("Rebuilding the index from the current library.")
        self._start_indexing()

    def _start_indexing(self) -> None:
        if self.indexer and self.indexer.isRunning():
            self._status("Indexing already running...")
            return

        if not self.embed_available:
            if not self._embed_notice_shown:
                self._append_assistant(
                    "Document search is unavailable until the embedding model is installed.\n"
                    "ollama pull nomic-embed-text"
                )
                self._embed_notice_shown = True
            self._status("Document search is unavailable.")
            return

        indexer_path = APP_DIR / "indexer.py"
        indexer_cwd = RESOURCE_ROOT
        if is_frozen():
            if not indexer_path.exists():
                QMessageBox.critical(
                    self,
                    "Indexing error",
                    "Indexing is not available in packaged mode unless the indexer is bundled.",
                )
                self._status("Indexing unavailable in packaged mode.")
                return
            runtime_root = DATA_DIR.parent
            runtime_app_dir = runtime_root / "app"
            runtime_app_dir.mkdir(parents=True, exist_ok=True)
            runtime_indexer = runtime_app_dir / "indexer.py"
            try:
                shutil.copy2(indexer_path, runtime_indexer)
            except Exception as e:
                QMessageBox.critical(self, "Indexing error", f"Failed to prepare indexer: {e}")
                self._status("Indexing failed.")
                return
            indexer_path = runtime_indexer
            indexer_cwd = runtime_root
        if not indexer_path.exists():
            QMessageBox.critical(self, "Indexing error", f"Missing indexer: {indexer_path}")
            self._status("Indexing failed.")
            return

        self.add_btn.setEnabled(False)
        self._status("Indexing in the background...")
        self.indexer = IndexerWorker(indexer_path, indexer_cwd)
        self.indexer.finished.connect(self._on_index_done)
        self.indexer.failed.connect(self._on_index_error)
        self.indexer.start()

    def _on_index_done(self, returncode: int, stdout: str, stderr: str) -> None:
        self.add_btn.setEnabled(True)
        if returncode != 0:
            self._show_index_error(stdout, stderr)
            self._status("Indexing failed.")
            return

        self._try_load_index()
        self._status("Indexing complete.")

    def _on_index_error(self, message: str) -> None:
        self.add_btn.setEnabled(True)
        QMessageBox.critical(self, "Indexing error", message)
        self._status("Indexing failed.")

    def _show_index_error(self, stdout: str, stderr: str) -> None:
        parts = []
        if stdout.strip():
            parts.append("STDOUT:\n" + stdout.strip())
        if stderr.strip():
            parts.append("STDERR:\n" + stderr.strip())
        detail = "\n\n".join(parts) if parts else "Index build failed."
        QMessageBox.critical(self, "Indexing error", detail)

    def _send(self) -> None:
        user_text = (self.input.text() or "").strip()
        normalised = normalise_user_input(user_text)
        if not user_text or not normalised:
            return
        if self.chat_worker and self.chat_worker.isRunning():
            return

        if normalised.lower().startswith("/remember "):
            text = normalised[len("/remember "):].strip()
            self.input.clear()
            self._append_user(normalised)
            if not text:
                self._append_assistant("Please provide the text you want me to remember.")
                return
            if not self._check_ollama(on_startup=False):
                return
            identity = extract_identity_from_text(text)
            if identity:
                text = f"My name is {identity}."
            rec = build_memory_record(
                text=text,
                source_type="user",
                source_ref="chat",
                confidence=0.9,
                with_embedding=self.embed_available,
            )
            append_memory_record(rec)
            self._append_assistant("Noted. I will remember that.")
            return

        if normalised.lower().strip() == "/memory":
            self.input.clear()
            self._append_user(normalised)
            self._print_memory_list()
            return

        if normalised.lower().startswith("/forget "):
            query = normalised[len("/forget "):].strip()
            self.input.clear()
            self._append_user(normalised)
            if not query:
                self._append_assistant("Please provide what you want me to forget.")
                return
            if not self._check_ollama(on_startup=False):
                return
            matches = search_memory(query, limit=5, embed_available=self.embed_available)
            if not matches:
                self._append_assistant("I could not find any matching memories to forget.")
                return
            records = load_memory()
            match_ids = {m.get("id") for m in matches}
            deleted = 0
            for r in records:
                if r.get("id") in match_ids and r.get("status") == "active":
                    r["status"] = "deleted"
                    r["updated_at"] = _now_iso()
                    deleted += 1
            write_memory(records)
            self._append_assistant(f"Forgot {deleted} memory item(s).")
            return

        if normalised.lower().startswith("/correct "):
            rest = normalised[len("/correct "):].strip()
            self.input.clear()
            self._append_user(normalised)
            if "->" not in rest:
                self._append_assistant("Please use: /correct <query> -> <replacement>")
                return
            query, replacement = [p.strip() for p in rest.split("->", 1)]
            if not query or not replacement:
                self._append_assistant("Please provide both a query and a replacement.")
                return
            if not self._check_ollama(on_startup=False):
                return
            matches = search_memory(query, limit=1, embed_available=self.embed_available)
            records = load_memory()
            supersedes_id = None
            if matches:
                supersedes_id = matches[0].get("id")
                for r in records:
                    if r.get("id") == supersedes_id and r.get("status") == "active":
                        r["status"] = "superseded"
                        r["updated_at"] = _now_iso()
            new_rec = build_memory_record(
                text=replacement,
                source_type="user",
                source_ref="chat",
                confidence=0.95,
                supersedes=supersedes_id,
                with_embedding=self.embed_available,
            )
            records.append(new_rec)
            write_memory(records)
            self._append_assistant("Corrected. I will use the updated memory.")
            return

        if normalised.lower().startswith("/pin "):
            mem_id = normalised[len("/pin "):].strip()
            self.input.clear()
            self._append_user(normalised)
            if not mem_id:
                self._append_assistant("Please provide a memory id to pin.")
                return
            records = load_memory()
            updated = False
            for r in records:
                if r.get("id") == mem_id:
                    r["pinned"] = True
                    r["updated_at"] = _now_iso()
                    updated = True
            write_memory(records)
            if updated:
                self._append_assistant("Pinned. I will keep that memory.")
            else:
                self._append_assistant("I could not find that memory id.")
            return

        if normalised.lower().strip() == "/sources":
            self.input.clear()
            self._append_user(normalised)
            if not self._last_sources:
                self._append_assistant("No sources yet. Ask a document question first.")
                return
            self._append_line("Vaultis: Sources:")
            for line in self._last_sources:
                self._append_line(f"  {line}")
            self._append_line("")
            return

        if not self._check_ollama(on_startup=False):
            return

        self.input.clear()
        _forced_mode, cleaned = parse_mode_prefix(normalised)
        display_text = cleaned if cleaned else user_text
        self._append_user(display_text)
        self._status("Thinking...")
        self.send_btn.setEnabled(False)

        self.chat_worker = ChatWorker(normalised, self.docs, self.embs, self.privacy_cb.isChecked())
        self.chat_worker.finished.connect(self._on_chat_done)
        self.chat_worker.failed.connect(self._on_chat_error)
        self.chat_worker.start()

    def _on_chat_done(self, mode: str, reply: str, sources: list, confidence: float) -> None:
        if mode == "grounded":
            self._append_assistant(reply, sources)
            self._status("Answered using documents.")
            self._last_sources = list(sources) if sources else []
        else:
            self._append_assistant(reply)
            self._status("Answered.")
            self._last_sources = []
        self.send_btn.setEnabled(True)

    def _on_chat_error(self, message: str) -> None:
        self.send_btn.setEnabled(True)
        QMessageBox.critical(self, "Vaultis error", message)
        self._status("Error talking to model.")


# --------------------
# CLI
# --------------------
def run_cli() -> None:
    print("Vaultis, local-first AI assistant")
    print("Documents never leave this machine.")
    print("Type 'exit' to quit.\n")

    try:
        docs, embs = load_index()
        print(f"Index loaded. {len(docs)} sections available.\n")
    except Exception as e:
        docs, embs = [], []
        print(f"Index not loaded: {e}\n")

    privacy_mode = True
    ans = input("Privacy mode ON (hides emails/phone numbers)? [Y/n]: ").strip().lower()
    if ans == "n":
        privacy_mode = False
        print("Vaultis: Privacy mode is OFF.\n")
    else:
        print("Vaultis: Privacy mode is ON.\n")

    while True:
        try:
            user_input = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nBye.")
            return

        if not user_input:
            continue
        if user_input.lower() in ("exit", "quit"):
            return

        forced_mode, cleaned = parse_mode_prefix(user_input)
        try:
            mode, reply, sources, confidence = answer_query(
                cleaned, docs, embs, privacy_mode, forced_mode=forced_mode
            )
            print(f"\nVaultis:\n{reply}\n")
            if mode == "grounded" and sources:
                print("Sources:")
                for line in sources:
                    print(" ", line)
                print("")
        except Exception as e:
            print(f"\nVaultis error: {e}\n")


def run_ui() -> None:
    app = QApplication([])
    win = VaultisUI()
    win.show()
    app.exec()


def main() -> None:
    parser = argparse.ArgumentParser(description="Vaultis - local-first AI assistant")
    parser.add_argument(
        "--ui",
        action="store_true",
        help="Launch the desktop UI (default when no flags are provided; --cli wins if both are set)",
    )
    parser.add_argument(
        "--cli",
        action="store_true",
        help="Run in terminal (CLI) mode; overrides --ui if both are set",
    )
    args = parser.parse_args()

    if args.cli:
        run_cli()
    else:
        run_ui()


if __name__ == "__main__":
    main()
