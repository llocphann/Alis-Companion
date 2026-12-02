# Alis-Companion

Ambient 3D liquid companions (**Aqua**, **Octo**, **Finn**, **Moby**, **Raya**, and **Chomp**) and a local-first AI assistant for the [**Alis**](https://github.com/llocphann/Alis) Wayland desktop shell.

<p align="center">
  <img src="assets/screenshots/companion-cast-thinking.png" alt="Alis-Companion liquid cast with Bubble-Integrated Thinking" width="100%" />
</p>

## Highlights

- **6-Cast Liquid Companions, Wardrobe & Gamification** — Switch across **Aqua**, **Octo**, **Finn** (Sonar Dolphin), **Moby** (Cozy Whale), **Raya** (Starlight Manta), and **Chomp** (Chibi Shark) with 3D water shaders, flush Dock-riding descent and playful 5-click `"shyHide"` retreat, automatic per-module auto-hide awareness, Wardrobe outfits & accessories, mastery XP progression, reading-book & cowork-laptop performances, and **Bubble-Integrated Thinking** (slow liquid bubbles while idle that smoothly form a 4-stage tinted harmonic orbit while thinking).
- **Floating Chat, Edgebar Pocket & Workspace Bridges** — Summon `AquaTalkCloud` on demand to pin conversations, filter threads, regenerate replies cleanly in place, save assistant responses to your Nexus Vault in one click, stage files in the inline Left Edgebar **Pocket**, bridge seamlessly with **Alis Files** and **Zen Browser**, and click **Mood**, **Energy**, and **Weight** chips synchronized with your Nexus Journal check-ins.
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

- **License:** GPL-3.0-or-later; imported source attribution is retained.
- **Release Schedule:** Maintained on a rolling development cadence on `main` alongside **Alis** (`dev` / `stable`).
