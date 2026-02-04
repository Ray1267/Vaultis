# Vaultis Security and Privacy

Vaultis is local-first by design and keeps user documents on-device while indexing locally.

## Network Behaviour

- No external services are contacted.
- The only network communication is to the local Ollama service at http://localhost:11434.

## Telemetry

- None.

## Data Storage

- Local library and local index only.
- Packaged mode stores data under `~/Desktop/vaultis/data/`.
- The index can contain extracted text and must be treated as sensitive.

## Do not commit

- `data/inbox`
- `data/index`
- `index.json`
- `embeddings.json`

## Privacy Mode

Privacy Mode redacts emails and UK phone numbers in outputs, but it is not a guarantee for all personal data types.

## Personal data warning

Avoid indexing documents such as CVs, passports, bank statements, driving licences, payslips, or medical records unless absolutely required.

## Threat model notes

Vaultis mitigates accidental cloud uploads and analytics exposure, but it is not a replacement for OS encryption, device controls, or data governance.
