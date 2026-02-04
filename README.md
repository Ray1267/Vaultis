# Vaultis

## What it is

Vaultis is a local-first assistant for searching and answering questions over private documents on your machine. Documents never leave the device, and answers can include citations to sources.

## Why Vaultis

- Runs offline after a one-time Ollama setup
- Keeps documents on-device with no uploads or training on user data
- Provides citeable answers with clear sources

## Requirements

- Python 3.9+
- Ollama running locally at http://localhost:11434
- Models pulled: `gemma3:1b` and `nomic-embed-text`

## Quick start (packaged app)

- Build the app:
  - `./build_macos.sh`
- Install the app:
  - `./install_app.sh`
- Run the app:
  - UI: open `/Applications/Vaultis.app`
  - CLI: `/Applications/Vaultis.app/Contents/MacOS/Vaultis --cli`

## Development run

- UI (helper script):
  - `./dev_run.sh`
- CLI (helper script):
  - `./dev_run.sh --cli`
- UI (direct):
  - `python app/vaultis.py`
- CLI (direct):
  - `python app/vaultis.py --cli`

## Models

Pull the required models once:

```bash
ollama pull gemma3:1b
ollama pull nomic-embed-text
```

## Data locations

- Repo (dev): `~/Desktop/Vaultis/`
- Packaged data: `~/Desktop/vaultis/`
- Dev index files:
  - `~/Desktop/Vaultis/data/index/index.json`
  - `~/Desktop/Vaultis/data/index/embeddings.json`
- Packaged index files:
  - `~/Desktop/vaultis/data/index/index.json`
  - `~/Desktop/vaultis/data/index/embeddings.json`

## Notes

- Vaultis only communicates with Ollama on localhost and does not contact external services.
- Index files are sensitive because they may contain extracted text; treat them as confidential.
- Documents stay on-device and are not used to train models.

Vaultis

Vaultis is a local-first AI assistant for macOS that runs entirely on your machine.
It combines fast local chat, document grounding, and optional long-term memory, without sending your data to the cloud.

Vaultis is designed for individuals and teams who want AI assistance without sacrificing privacy, ownership, or control.

Key features
	•	Local-first by design – all processing happens on your machine via Ollama
	•	Chat + document grounding – ask questions against your own PDFs, docs, and files
	•	Optional long-term memory – the assistant only remembers what you explicitly tell it to
	•	Privacy mode – automatically hides emails, phone numbers, and sensitive details
	•	No uploads, no telemetry, no training on your data
	•	macOS app bundle – runs as a native desktop application

How it works
	•	Uses Ollama for local LLM and embedding models
	•	Indexes documents locally for semantic search and grounded answers
	•	Gracefully degrades when embeddings are unavailable, chat always remains usable
	•	Clear separation between general chat and document-based answers

What Vaultis is not
	•	Not a cloud service
	•	Not a chatbot that silently trains on your data
	•	Not dependent on external APIs

Status

Vaultis is under active development.
The foundation is stable, and the project is evolving towards a polished, production-ready local AI workspace.

