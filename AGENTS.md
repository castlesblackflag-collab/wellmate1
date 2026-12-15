# AGENTS.md

Guidance for any AI assistant working in this repo (Claude Code, Gemini, Codex and others).

This repo holds two services:

- `sage-engine/`: the engine behind **Sage**, The Wellmate's conversational health guide.
  Start with `sage-engine/CLAUDE.md` (working rules, despite the name it applies to every
  assistant) and `sage-engine/docs/layers-and-terms.md` (shared words and the layer map).
- `app/`: the Provider Finder service. See the root `CLAUDE.md`.

The most important shared term: **the brain** is everything The Wellmate builds (knowledge
library, memory, rules, persona, tools, the turn loop). **The language layer** is Gemini on
Vertex AI, which reads and writes language and can be swapped. Never call the language model
"the brain", and never describe adding knowledge as "training" Sage.
