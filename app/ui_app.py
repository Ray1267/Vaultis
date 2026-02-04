import warnings

# Suppress the LibreSSL warning BEFORE importing requests/urllib3
warnings.filterwarnings("ignore", message=".*urllib3 v2 only supports OpenSSL.*")
warnings.filterwarnings("ignore", message=".*NotOpenSSLWarning.*")
try:
    from urllib3.exceptions import NotOpenSSLWarning
    warnings.simplefilter("ignore", NotOpenSSLWarning)
except Exception:
    pass

import json
import math
import re
from pathlib import Path
from typing import Dict, List, Tuple

import requests
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTextEdit,
    QMessageBox,
    QSplitter,
    QCheckBox,
)

# --------------------
# Config
# --------------------
ROOT = Path(__file__).resolve().parent.parent
INDEX_JSON = ROOT / "data" / "index" / "index.json"
EMB_JSON = ROOT / "data" / "index" / "embeddings.json"

BASE_URL = "http://localhost:11434"
CHAT_MODEL = "gemma3:1b"
EMBED_MODEL = "nomic-embed-text"

# UI tuning
TOP_DOCS = 50
TOP_CHUNKS = 15        # reduce density, show fewer, higher quality
ASK_TOP_CHUNKS = 8
DEBOUNCE_MS = 180

# --------------------
# Ollama helpers
# --------------------
def ollama_embed(text: str) -> List[float]:
    payload = {"model": EMBED_MODEL, "prompt": text}
    r = requests.post(f"{BASE_URL}/api/embeddings", json=payload, timeout=600)
    r.raise_for_status()
    return r.json()["embedding"]


def ollama_chat(prompt: str) -> str:
    payload = {"model": CHAT_MODEL, "prompt": prompt, "stream": False}
    r = requests.post(f"{BASE_URL}/api/generate", json=payload, timeout=600)
    r.raise_for_status()
    return r.json().get("response", "").strip()


QUESTION_TRIGGERS = (
    "what", "why", "how", "who", "when", "where", "which",
    "summarise", "summarize", "explain", "compare", "draft",
    "list", "extract", "create", "generate", "give me"
)

def is_question_intent(text: str) -> bool:
    t = (text or "").strip().lower()
    if not t:
        return False
    if t.endswith("?"):
        return True
    for w in QUESTION_TRIGGERS:
        if t.startswith(w + " "):
            return True
    # Longer text usually means the user wants an answer, not a keyword search
    if len(t.split()) >= 6:
        return True
    return False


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
# Load index
# --------------------
def load_index() -> Tuple[List[dict], List[List[float]]]:
    if not INDEX_JSON.exists() or not EMB_JSON.exists():
        raise FileNotFoundError(
            "Missing index files.\n"
            f"Expected:\n- {INDEX_JSON}\n- {EMB_JSON}\n\n"
            "Run:\n  python app/indexer.py\n"
            "after placing docs into:\n  data/inbox/"
        )

    docs = json.loads(INDEX_JSON.read_text(encoding="utf-8"))
    embs = json.loads(EMB_JSON.read_text(encoding="utf-8"))

    if len(docs) != len(embs):
        raise ValueError("Index and embeddings length mismatch.")

    return docs, embs


# --------------------
# Privacy helpers
# --------------------
EMAIL_RE = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I)
UK_PHONE_RE = re.compile(r"\b(?:\+44\s?7\d{3}|\(?07\d{3}\)?)\s?\d{3}\s?\d{3}\b")

def redact_contacts(text: str) -> str:
    text = EMAIL_RE.sub("[REDACTED_EMAIL]", text)
    text = UK_PHONE_RE.sub("[REDACTED_PHONE]", text)
    return text


# --------------------
# Search engine
# --------------------
def search_all_chunks(docs, embs, query: str, limit: int = 200) -> List[Tuple[float, int]]:
    q = query.strip()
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


def build_doc_scores(docs, scored_chunks: List[Tuple[float, int]]) -> Dict[str, float]:
    best: Dict[str, float] = {}
    for score, idx in scored_chunks:
        sf = docs[idx].get("source_file", "")
        if not sf:
            continue
        if (sf not in best) or (score > best[sf]):
            best[sf] = score
    return best


def doc_filtered_list(all_docs: List[str], query: str, doc_scores: Dict[str, float]) -> List[str]:
    q = query.strip().lower()
    if not q:
        return all_docs[:TOP_DOCS]
    ranked = sorted(doc_scores.items(), key=lambda kv: kv[1], reverse=True)
    return [name for name, _ in ranked[:TOP_DOCS]]


def chunks_for_doc(docs, scored_chunks: List[Tuple[float, int]], doc_name: str, top_n: int) -> List[dict]:
    hits = []
    for score, idx in scored_chunks:
        d = docs[idx]
        if d.get("source_file", "") == doc_name:
            hits.append({
                "score": score,
                "source_file": doc_name,
                "text": d.get("text", ""),
            })
            if len(hits) >= top_n:
                break
    return hits


def top_chunks_global(docs, scored_chunks: List[Tuple[float, int]], top_n: int) -> List[dict]:
    """Top chunks across all docs, used for question answering without forcing a doc selection."""
    out = []
    for score, idx in scored_chunks[:top_n]:
        d = docs[idx]
        out.append({
            "score": score,
            "source_file": d.get("source_file", ""),
            "text": d.get("text", ""),
        })
    return out


def clean_snippet(text: str, max_len: int = 110) -> str:
    s = (text or "").replace("\n", " ").strip()
    s = re.sub(r"\s+", " ", s)
    if len(s) > max_len:
        s = s[:max_len].rstrip() + "…"
    return s


# --------------------
# UI
# --------------------
class VaultisUI(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Vaultis, Local-first AI Assistant")
        self.resize(1280, 760)

        self.docs, self.embs = load_index()
        self.all_doc_names = sorted({d.get("source_file", "") for d in self.docs if d.get("source_file", "")})

        self.last_scored_chunks: List[Tuple[float, int]] = []
        self.current_doc: str = ""
        self.current_doc_chunks: List[dict] = []

        self._build_ui()
        self._wire()

        self.timer = QTimer(self)
        self.timer.setInterval(DEBOUNCE_MS)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._run_search)

        self._populate_docs(self.all_doc_names[:TOP_DOCS])
        self.status_label.setText(f"Loaded {len(self.all_doc_names)} documents. Type to search, press Enter to ask.")

    def _build_ui(self):
        root = QWidget()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)

        header = QHBoxLayout()
        title = QLabel("Vaultis")
        title.setStyleSheet("font-size: 22px; font-weight: 700;")
        subtitle = QLabel("Local-first answers with citations. No uploads, no drama.")
        subtitle.setStyleSheet("color: #666;")

        header.addWidget(title)
        header.addSpacing(10)
        header.addWidget(subtitle)
        header.addStretch(1)

        self.privacy_cb = QCheckBox("Privacy mode (hide emails/phones)")
        self.privacy_cb.setChecked(True)
        header.addWidget(self.privacy_cb)

        outer.addLayout(header)

        bar = QHBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Type keywords to search, press Enter to ask a question")
        self.ask_btn = QPushButton("Ask Vaultis")
        self.ask_btn.setEnabled(False)

        bar.addWidget(QLabel("Input:"))
        bar.addWidget(self.search_input, 1)
        bar.addWidget(self.ask_btn)
        outer.addLayout(bar)

        split = QSplitter(Qt.Horizontal)

        # Left: docs
        left = QWidget()
        left_l = QVBoxLayout(left)
        left_l.addWidget(QLabel("Documents"))
        self.docs_list = QListWidget()
        left_l.addWidget(self.docs_list, 1)
        split.addWidget(left)

        # Middle: chunks
        mid = QWidget()
        mid_l = QVBoxLayout(mid)
        mid_title = QLabel("Top matches")
        mid_l.addWidget(mid_title)

        mid_hint = QLabel("These are the most relevant excerpts. Select one to preview.")
        mid_hint.setStyleSheet("color: #777; font-size: 12px;")
        mid_l.addWidget(mid_hint)

        self.chunks_list = QListWidget()
        mid_l.addWidget(self.chunks_list, 1)
        split.addWidget(mid)

        # Right: preview + answer
        right = QWidget()
        right_l = QVBoxLayout(right)

        self.doc_label = QLabel("Preview")
        right_l.addWidget(self.doc_label)

        self.preview = QTextEdit()
        self.preview.setReadOnly(True)
        right_l.addWidget(self.preview, 2)

        right_l.addWidget(QLabel("Answer"))
        self.answer = QTextEdit()
        self.answer.setReadOnly(True)
        right_l.addWidget(self.answer, 3)

        split.addWidget(right)
        split.setSizes([330, 420, 530])

        outer.addWidget(split, 1)

        self.status_label = QLabel("")
        self.status_label.setStyleSheet("color: #666;")
        outer.addWidget(self.status_label)

    def _wire(self):
        self.search_input.textChanged.connect(self._on_text_changed)
        self.search_input.returnPressed.connect(self._on_enter)
        self.docs_list.currentRowChanged.connect(self._on_doc_selected)
        self.chunks_list.currentRowChanged.connect(self._on_chunk_selected)
        self.ask_btn.clicked.connect(self._ask)

    def _populate_docs(self, doc_names: List[str]):
        self.docs_list.clear()
        for name in doc_names:
            self.docs_list.addItem(QListWidgetItem(name))
        if doc_names:
            self.docs_list.setCurrentRow(0)

    def _on_text_changed(self, _):
        # Always keep Ollama available. Privacy mode only affects redaction.
        self.ask_btn.setEnabled(False)
        self.timer.start()

    def _on_enter(self):
        """
        Press Enter:
        - If it's a question, answer using Ollama + retrieved chunks (global, not doc-locked).
        - If it's not a question, just run search.
        """
        q = self.search_input.text().strip()
        if not q:
            return
        if is_question_intent(q):
            self._ask(global_mode=True)
        else:
            self._run_search()

    def _run_search(self):
        q = self.search_input.text().strip()
        self.answer.clear()
        self.preview.clear()
        self.chunks_list.clear()
        self.ask_btn.setEnabled(False)

        if not q:
            self._populate_docs(self.all_doc_names[:TOP_DOCS])
            self.status_label.setText("Type to search, press Enter to ask.")
            return

        try:
            self.status_label.setText("Searching locally…")
            scored = search_all_chunks(self.docs, self.embs, q, limit=250)
            self.last_scored_chunks = scored

            doc_scores = build_doc_scores(self.docs, scored)
            doc_names = doc_filtered_list(self.all_doc_names, q, doc_scores)

            if not doc_names:
                self.docs_list.clear()
                self.status_label.setText("No matches. Try different keywords.")
                return

            self._populate_docs(doc_names)
            self.status_label.setText(f"Found {len(doc_names)} matching documents. Select one to preview excerpts.")
        except Exception as e:
            QMessageBox.critical(self, "Search error", str(e))
            self.status_label.setText("Search error.")

    def _on_doc_selected(self, row: int):
        if row < 0 or row >= self.docs_list.count():
            return

        self.current_doc = self.docs_list.item(row).text()
        q = self.search_input.text().strip()
        if not q:
            q = self.current_doc

        try:
            if not self.last_scored_chunks or (self.search_input.text().strip() == ""):
                self.last_scored_chunks = search_all_chunks(self.docs, self.embs, q, limit=250)

            hits = chunks_for_doc(self.docs, self.last_scored_chunks, self.current_doc, TOP_CHUNKS)
            self.current_doc_chunks = hits

            self.chunks_list.clear()
            for i, h in enumerate(hits, start=1):
                # Keep the list clean: no score spam, just readable excerpt
                snippet = clean_snippet(h["text"], max_len=125)
                self.chunks_list.addItem(QListWidgetItem(f"{i}. {snippet}"))

            if hits:
                self.chunks_list.setCurrentRow(0)
                self.ask_btn.setEnabled(True)
                self.status_label.setText(f"Selected: {self.current_doc}. Enter asks, typing narrows.")
            else:
                self.ask_btn.setEnabled(False)
                self.status_label.setText(f"Selected: {self.current_doc}. No relevant excerpts for this query.")
        except Exception as e:
            QMessageBox.critical(self, "Doc selection error", str(e))
            self.status_label.setText("Error selecting document.")

    def _on_chunk_selected(self, row: int):
        if row < 0 or row >= len(self.current_doc_chunks):
            return
        h = self.current_doc_chunks[row]
        txt = h["text"]
        if self.privacy_cb.isChecked():
            txt = redact_contacts(txt)
        self.doc_label.setText(f"Preview , {self.current_doc}")
        self.preview.setPlainText(txt)

    def _ask(self, global_mode: bool = False):
        """
        If global_mode=True:
          Build context from top chunks across ALL documents.
        Else:
          Use the selected document's top chunks.
        """
        q = self.search_input.text().strip()
        if not q:
            QMessageBox.information(self, "No input", "Type a question or keyword first.")
            return

        try:
            # Ensure we have chunk scores for this query
            self.status_label.setText("Retrieving context…")
            scored = search_all_chunks(self.docs, self.embs, q, limit=250)
            self.last_scored_chunks = scored

            if global_mode:
                chosen = top_chunks_global(self.docs, scored, ASK_TOP_CHUNKS)
                chosen_label = "multiple documents"
            else:
                if not self.current_doc:
                    # If nothing selected, fall back to global automatically
                    chosen = top_chunks_global(self.docs, scored, ASK_TOP_CHUNKS)
                    chosen_label = "multiple documents"
                else:
                    chosen = chunks_for_doc(self.docs, scored, self.current_doc, ASK_TOP_CHUNKS)
                    chosen_label = self.current_doc

            if not chosen:
                QMessageBox.information(self, "No context", "No relevant excerpts found for that query.")
                return

            # Build prompt blocks + citations
            blocks = []
            cite_map = []
            for i, h in enumerate(chosen, start=1):
                text = h["text"]
                if self.privacy_cb.isChecked():
                    text = redact_contacts(text)

                src = h.get("source_file", "") or "Unknown file"
                blocks.append(f"[Source {i}] File: {src}\nText: {text}")
                cite_map.append(f"[{i}] {src}")

            context = "\n\n".join(blocks)

            privacy_rule = (
                "Do NOT output emails, phone numbers, or addresses. Redact if present.\n"
                if self.privacy_cb.isChecked()
                else "You may include relevant specifics from the sources.\n"
            )

            prompt = (
                "You are Vaultis, a local-first assistant.\n"
                "Answer using ONLY the sources provided.\n"
                + privacy_rule +
                "Avoid long quotes, summarise instead.\n"
                "If the answer is not in the sources, say you don't have enough information.\n\n"
                f"{context}\n\n"
                f"Question: {q}\n\n"
                "Return:\n"
                "1) Answer (short, direct)\n"
                "2) Citations like [1], [2]\n"
            )

            self.status_label.setText("Thinking locally…")
            reply = ollama_chat(prompt)
            if self.privacy_cb.isChecked():
                reply = redact_contacts(reply)

            # Append a neat source list so it feels less like chaos
            sources_block = "\n\nSources used:\n" + "\n".join(f"  {x}" for x in cite_map)

            self.answer.setPlainText(reply + sources_block)
            self.status_label.setText(f"Answered using {chosen_label}.")
            self.ask_btn.setEnabled(True)

        except Exception as e:
            QMessageBox.critical(self, "Vaultis error", str(e))
            self.status_label.setText("Error asking model.")


def main():
    app = QApplication([])
    win = VaultisUI()
    win.show()
    app.exec()


if __name__ == "__main__":
    main()