# Alis-Companion

[![Last Commit](https://img.shields.io/github/last-commit/llocphann/Alis-Companion?style=for-the-badge&label=LAST%20COMMIT&labelColor=1e202b&color=8ad7eb&logo=git&logoColor=cad3f5)](https://github.com/llocphann/Alis-Companion/commits)
[![Stars](https://img.shields.io/github/stars/llocphann/Alis-Companion?style=for-the-badge&label=STARS&labelColor=1e202b&color=86dbd7&logo=starship&logoColor=cad3f5)](https://github.com/llocphann/Alis-Companion/stargazers)
[![Repo Size](https://img.shields.io/github/repo-size/llocphann/Alis-Companion?style=for-the-badge&label=SIZE&labelColor=1e202b&color=86dbce&logo=files&logoColor=cad3f5)](https://github.com/llocphann/Alis-Companion)
[![License](https://img.shields.io/github/license/llocphann/Alis-Companion?style=for-the-badge&label=LICENSE&labelColor=1e202b&color=86dbc0&logo=gnu&logoColor=cad3f5)](LICENSE)

Ambient 3D liquid companions (**Aqua**, **Octo**, **Finn**, **Moby**, **Raya**, and **Chomp**) and a local-first AI assistant for the [**Alis**](https://github.com/llocphann/Alis) Wayland desktop shell.

<p align="center">
  <img src="assets/screenshots/companion-cast-thinking.png" alt="Alis-Companion liquid cast with Bubble-Integrated Thinking" width="100%" />
</p>

## Highlights

- **6-Cast Liquid Companions, 6-Tier Wardrobe & Gamification** — Switch across **Aqua**, **Octo**, **Finn** (Sonar Dolphin), **Moby** (Cozy Whale), **Raya** (Starlight Manta), and **Chomp** (Chibi Shark) with 3D water shaders, flush Dock-riding descent and playful 5-click `"shyHide"` retreat, automatic per-module auto-hide awareness, progressive **Common -> Mythic** Wardrobe outfits, accessories, and behavior infusion, mastery XP progression, reading-book & cowork-laptop performances, and **Bubble-Integrated Thinking** (slow liquid bubbles while idle that smoothly form a 4-stage tinted harmonic orbit while thinking).
- **Floating Chat, Ambient Cloud, Edgebar Pocket & Bridges** — Summon a clean frameless `AquaTalkCloud` popup or non-overlapping **Ambient Cloud** remark footer on demand to pin conversations, filter threads, regenerate replies in place, save assistant responses to your Nexus Vault in one click, stage files in the inline Left Edgebar **Pocket**, bridge cleanly with **Alis Files** and **Zen Browser**, and click **Mood**, **Energy**, and **Weight** chips synchronized with your Nexus Journal check-ins.
- **Standalone `/swarm` Multi-Agent Workspace** — Trigger `/swarm` right from the Chatbox composer or toggle the collapsible Right Sidebar (`Board` | `Members` | `Graph`) to follow coordinated sub-tasks visually without leaving your chat flow.
- **Local Tools & Unified Nexus Vault RAG** — Query local desktop state (including Alis weather updates and system context) under strict local-only defaults, and index Markdown knowledge notes in your Nexus Vault (`90_System/99_RAG/`) backed by an external SQLite FTS5 store (`nexus_rag.db`) that avoids vault sync conflicts.
- **Voice & Adaptive Reasoning** — Speak directly with sound-reactive waveform feedback, single-voice streaming neural TTS (`en-US-AvaMultilingualNeural`), and **Auto Thinking Effort** routing calibrated to prompt complexity.

<p align="center">
  <img src="assets/screenshots/companion-chat-swarm.png" alt="Alis-Companion Chatbox with Mood/Energy/Weight check-ins, Nexus RAG reply, and standalone Swarm Right Sidebar" width="100%" />
</p>

## Installation

Install `Alis-Companion` into your user data directory alongside **Alis** (`hostApi: 1`) from a clean git checkout:

```sh
python3 scripts/install.py install
```

To remove the installed companion bundle cleanly without removing Alis core:

```sh
python3 scripts/install.py uninstall
```

Settings for **Companion** and **AI** appear inside **Alis Settings → Abyss & Bar**.

## Documentation & Links

- [Documentation Index](docs/README.md) — runtime boundaries, Unified Nexus RAG storage layout, and dormant context protocol reference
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
