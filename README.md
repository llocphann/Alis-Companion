# Alis-Companion

[![Last Commit](https://img.shields.io/github/last-commit/llocphann/Alis-Companion?style=for-the-badge&label=LAST%20COMMIT&labelColor=1e202b&color=8ad7eb&logo=git&logoColor=cad3f5)](https://github.com/llocphann/Alis-Companion/commits)
[![Stars](https://img.shields.io/github/stars/llocphann/Alis-Companion?style=for-the-badge&label=STARS&labelColor=1e202b&color=86dbd7&logo=starship&logoColor=cad3f5)](https://github.com/llocphann/Alis-Companion/stargazers)
[![Repo Size](https://img.shields.io/github/repo-size/llocphann/Alis-Companion?style=for-the-badge&label=SIZE&labelColor=1e202b&color=86dbce&logo=files&logoColor=cad3f5)](https://github.com/llocphann/Alis-Companion)
[![License](https://img.shields.io/github/license/llocphann/Alis-Companion?style=for-the-badge&label=LICENSE&labelColor=1e202b&color=86dbc0&logo=gnu&logoColor=cad3f5)](LICENSE)

Ambient 3D liquid companions (**Aqua**, **Octo**, **Finn**, **Moby**, **Raya**, and **Chomp**) and a local-first AI assistant for [**Alis**](https://github.com/llocphann/Alis) (`hostApi: 1`).

## Highlights

- **6-Cast & 6-Tier Wardrobe** — Switch across Aqua, Octo, Finn, Moby, Raya, and Chomp with Bubble-Integrated Thinking, 3D screen-door camera occlusion fade, and Common -> Mythic Wardrobe perks.
- **Frameless Chat, Ambient Cloud & Pocket** — Non-overlapping remark cloud, inline Left Edgebar Pocket, and Journal Mood/Energy/Weight check-in chips.
- **Standalone `/swarm` Workspace** — Multi-agent `Board | Members | Graph` right sidebar featuring a layered DAG topology graph, symmetric role chips, and consolidated kickoff briefs synced directly with the Chatbox composer.
- **Unified Nexus Vault RAG** — Indexes `<vault>/90_System/99_RAG/` via external FTS5 SQLite (`nexus_rag.db`) with live Alis telemetry tools.
- **Voice & Adaptive Reasoning** — Sound-reactive waveform capture, `en-US-AvaMultilingualNeural` streaming TTS, and mmBERT Auto Thinking Effort.

## Visual Showcase

| Desktop Companion & Settings | Frameless Chatbox & Check-ins |
| :---: | :---: |
| ![Alis-Companion Desktop & Settings](assets/screenshots/companion-cast-thinking.png) | ![Alis-Companion Chatbox](assets/screenshots/companion-chat-swarm.png) |

| Standalone `/swarm` · Board, Members & DAG Graph | |
| :---: | :---: |
| ![Alis-Companion Swarm DAG Graph](assets/screenshots/companion-swarm-graph.png) | |

## Installation

```sh
python3 scripts/install.py install
python3 scripts/install.py uninstall
```

Configure **Companion** and **AI** inside **Alis Settings → Abyss & Bar**.

## Documentation & Links

- [Documentation Index](docs/README.md) — runtime boundaries, Unified Nexus RAG storage layout, and context protocol reference
- [Alis-Companion GitHub Issues](https://github.com/llocphann/Alis-Companion/issues) — active bug reports and feature tracking
- [Alis Core Shell](https://github.com/llocphann/Alis) — Wayland host shell (`dev` / `stable`)

---

## Star History

<a href="https://www.star-history.com/#llocphann/Alis-Companion&Date">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=llocphann/Alis-Companion&type=Date&theme=dark" />
    <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/svg?repos=llocphann/Alis-Companion&type=Date" />
    <img alt="Star History Chart" src="https://api.star-history.com/svg?repos=llocphann/Alis-Companion&type=Date" />
  </picture>
</a>

---

- **Development Environment:** Developed on a ThinkPad T14 Gen 4 (Arch Linux / Niri) alongside **Alis** (`dev` / `stable`).
- **License:** GPL-3.0-or-later. See [LICENSE](LICENSE).
