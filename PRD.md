# Vaultis, Product Requirements Document (PRD)

## Overview

Vaultis is a local-first AI assistant for searching and answering questions over private documents on a user’s machine. It is designed for teams who need fast, citeable answers without sending documents to cloud services.

## Problem Statement

Teams store critical information across PDFs, Word documents, spreadsheets, and folders. Finding answers is slow and error-prone, and using cloud AI introduces unacceptable privacy and compliance risks for sensitive content.

## Goals

- Provide quick, useful answers grounded in local documents.
- Always keep documents on-device, no uploads.
- Provide citations so users can verify sources.
- Make ingestion simple: add a file or folder, index in the background.

## Non-Goals

- No cloud syncing or remote storage.
- No user tracking, telemetry, or analytics.
- No model training on user documents.
- No multi-user permissions system in MVP.

## Target Users

- Operations
- Compliance
- HR and recruitment (with strict controls)
- Legal and contract teams
- Directors and management

## User Stories

- As a user, I can add a folder of documents and ask questions in plain English.
- As a user, I can see which documents were used for an answer.
- As a user, I can rebuild the index if I remove documents.
- As a user, I can enable Privacy Mode to redact emails and phone numbers in outputs.
- As a user, I am warned if Ollama or required models are missing.

## Functional Requirements

### Document Ingestion

- Add individual files.
- Add folders (recursive).
- Copy added content into a controlled local library folder.
- Optional ignore rules to avoid indexing personal or sensitive files.

### Indexing

- Runs in the background.
- Produces a local index for retrieval.
- Supports rebuilding and clearing.
- Never requires internet access.

### Q&A

- Default behaviour is automatic:
  - Use document-grounded answers when confidence is high.
  - Otherwise respond as general chat.
- Provide citations for grounded answers.
- Privacy Mode redacts email addresses and UK phone numbers.

### Dependency Handling

- Detect whether Ollama is running.
- Detect whether required models exist.
- Provide clear “how to fix” guidance.

## UX Requirements

- Clean chat UI, single panel.
- Plus button for adding files and folders, plus library management actions.
- Privacy Mode toggle visible at all times.
- No confusing panes, no “preview” workflow.

## Success Metrics

- A user can add documents and get a cited answer in under 60 seconds (after indexing).
- 0 network uploads of user documents.
- Stakeholders accept the security posture without extra controls.

## Assumptions and Constraints

- Ollama is a one-time local dependency.
- Model selection and performance depend on local hardware.
- Index size and speed depend on volume of documents and RAM.

## Out of Scope (Future)

- Windows packaging
- Signing and notarisation for distribution
- User permissions, profiles, or shared libraries
- On-device encryption of the library folder
