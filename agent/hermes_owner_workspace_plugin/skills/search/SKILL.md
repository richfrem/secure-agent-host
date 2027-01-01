---
name: search
description: Search your saved ideas and research, by words and by meaning. Never the web.
version: 1.0.0
metadata:
  hermes:
    tags: [search, notes]
    category: productivity
---

# Search saved notes

The owner-workspace add-on normally answers `/search` itself, before you see it. If you are reading this, it didn't.

1. Call `search_notes` with the user's exact words.
2. Show its result unchanged. It is already formatted.
3. To open a result, call `show_note` with its number.
