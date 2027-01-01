---
name: __NAME__
description: __DESCRIPTION__
version: 1.0.0
platforms:
  - linux
  - macos
metadata:
  hermes:
    tags:
      - digest
      - briefings
      - research
    category: __CATEGORY__
    related_skills:
      - view-research
---

# __TITLE__

> **INTERIM TEMPLATE:** Writes `/sandbox/work/briefings/*.md` and `/sandbox/work/research/*.md` files by hand until the shared `save_research` tool ([0027]) is built. See `draft-hermes-digest-skill.md` for the planned shared-tool version.

__DESCRIPTION__

## Scope & Safety

- Write recurring digests under `/sandbox/work/briefings/` and durable findings under `/sandbox/work/research/`.
- Keep all outputs plain UTF-8 Markdown (`<= 2 MiB`), fence untrusted web snippets, and strip control characters.
- Never create `.sqlite` or `.db` files, and never reference host-only paths or tools.

## Workflow

1. **Collect & deduplicate items:** Fetch candidate updates for the current window and fence any external quotes.
2. **Write briefing:** Save the recurring summary to `/sandbox/work/briefings/YYYY-MM-DD-__NAME__.md`.
3. **Emit durable research notes:** For any high-signal finding worth keeping long-term, write a standalone `# Research: <topic>` file to `/sandbox/work/research/YYYY-MM-DD-HHMMSS-<slug>.md` with `Saved:`, `Skill: __NAME__`, `Idea-Ref:`, `Summary`, `Sources`, `Disagreements / Open Questions`, and `Suggested Next Experiments`.
