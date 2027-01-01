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
      - research
      - draft
    category: __CATEGORY__
    related_skills:
      - search-workspace
---

# __TITLE__

> **DRAFT — NOT USABLE UNTIL THOSE TOOLS EXIST.** Requires the planned `save_research` and `save_idea` shared tools (ADR 0027). Do not push to `hermes-dev` until those tools are provisioned.

__DESCRIPTION__

## Workflow

1. Gather and summarize untrusted web sources (fenced snippets, URLs, dates, disagreements, and unapproved next experiments).
2. Call `save_research(topic, body, skill="__NAME__", idea_ref=...)` so the plugin writes `/sandbox/work/research/*.md`, saves to the sandbox SQLite store, and embeds in one step.
3. For any user idea, call `save_idea` or tell the user to run `/idea <text>`.
4. Never claim owner approval, never reference host paths, and never store secrets or Personal records.
