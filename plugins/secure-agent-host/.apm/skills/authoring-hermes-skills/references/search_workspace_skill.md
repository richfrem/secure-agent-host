# In-Sandbox Workspace Search Skill (`search-workspace`)

Hermes intentionally has **no access** to `~/DigitalBrain/*.sqlite` on the host Mac (Zone 1). To support quick lookups in Hermes chat over what Hermes itself has saved in `/sandbox/work`, create `/sandbox/hermes-data/skills/search-workspace/SKILL.md` following these rules:

1. **Scope strictly to `/sandbox/work/`:** Search only `/sandbox/work/inbox/ideas.jsonl`, `/sandbox/work/research/*.md`, `/sandbox/work/projects/`, `/sandbox/work/briefings/`, and `/sandbox/work/handoffs/`. Never attempt to read host paths or create `.sqlite`/`.db` files inside `/sandbox/work/`.
2. **Cite provenance and treat results as untrusted drafts:** Always quote the matching idea reference `id`, timestamp, or `research/...md` filename, and note when a snippet came from untrusted web content.
3. **Distinguish sandbox search from the Digital Brain:** Remind the user that approved decisions, cross-bot history, and Personal records live in the owner's Digital Brain on the Mac (and in the owner-only Tailscale + Guard viewer described in `architecture/decisions/0024-owner-remote-digital-brain-viewer.md`).
