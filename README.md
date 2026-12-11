# Alis-Companion

[![Last Commit](https://img.shields.io/github/last-commit/llocphann/Alis-Companion?style=for-the-badge&label=LAST%20COMMIT&labelColor=1e202b&color=8ad7eb&logo=git&logoColor=cad3f5)](https://github.com/llocphann/Alis-Companion/commits)
[![Stars](https://img.shields.io/github/stars/llocphann/Alis-Companion?style=for-the-badge&label=STARS&labelColor=1e202b&color=86dbd7&logo=starship&logoColor=cad3f5)](https://github.com/llocphann/Alis-Companion/stargazers)
[![Repo Size](https://img.shields.io/github/repo-size/llocphann/Alis-Companion?style=for-the-badge&label=SIZE&labelColor=1e202b&color=86dbce&logo=files&logoColor=cad3f5)](https://github.com/llocphann/Alis-Companion)
[![License](https://img.shields.io/github/license/llocphann/Alis-Companion?style=for-the-badge&label=LICENSE&labelColor=1e202b&color=86dbc0&logo=gnu&logoColor=cad3f5)](LICENSE)

Ambient 3D liquid companions (**Aqua**, **Octo**, **Finn**, **Moby**, **Raya**, and **Chomp**) and a local-first AI assistant for [**Alis**](https://github.com/llocphann/Alis) (`hostApi: 1`).

## Visual Showcase

<table>
  <tr>
    <td width="50%"><img src="assets/screenshots/companion-cast-thinking.png" alt="Alis-Companion Desktop & Settings" /></td>
    <td width="50%"><img src="assets/screenshots/companion-chat-swarm.png" alt="Alis-Companion Chatbox & Check-ins" /></td>
  </tr>
  <tr>
    <td colspan="2" align="center"><img src="assets/screenshots/companion-swarm-graph.png" alt="Alis-Companion Swarm DAG Graph" /></td>
  </tr>
</table>

## Installation

```sh
make install
make uninstall
```

Builds `alis-companiond` and stages the package via `scripts/install.py`. Apply changes with `alis ipc alisCompanion refresh` or by restarting `alis.service`, then configure **Companion** and **AI** inside **Alis Settings → Abyss & Bar**.

## Documentation

- [Documentation Index](docs/README.md) — runtime architecture, `Alis Files` picker integration, Cloud/Local LLM routing, standalone `/swarm`, MCP registry & upgrades, Unified Nexus Vault RAG, security hardening, and Rust daemon internals
- [Context Protocol v1](docs/ALIS_COMPANION_CONTEXT_PROTOCOL_V1.md) — opt-in host-to-companion behavioral signal contract (`AquaContextProtocol.js`)
- [Scripts & Validation Reference](scripts/README.md) — isolated qualification suite (`validate.py`), installer, commit attribution checks, and authoring tools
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
