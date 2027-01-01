---
name: __NAME__
description: __DESCRIPTION__
version: 0.1.0-draft
platforms:
  - linux
  - macos
metadata:
  hermes:
    tags:
      - search
      - draft
    category: __CATEGORY__
    related_skills:
      - view-research
---

# __TITLE__

> **DRAFT — NOT USABLE UNTIL THOSE TOOLS EXIST.** Requires the planned `/search` command and shared sandbox search tool (ADR 0027). Do not push to `hermes-dev` until those tools are provisioned.

__DESCRIPTION__

## Workflow

1. Call the shared sandbox search tool (`/search --mode hybrid|keyword|phrase|semantic <query>`) backed by the sandbox's own SQLite and vector database.
2. Return matched record IDs, match types, semantic scores, and untrusted draft labels.
3. Remind the user that Hermes only searches its own sandbox database and has no access to the owner's Mac Digital Brain or Personal partition.
