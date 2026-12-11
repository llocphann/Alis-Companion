# Companion Tools & Validation Reference

## Primary Qualification Entry Point

Run the isolated qualification suite in 100% silent / zero-focus mode (never targeting a live `WAYLAND_DISPLAY` or `DISPLAY`):

```sh
env -u WAYLAND_DISPLAY -u DISPLAY QT_QPA_PLATFORM=offscreen \
  python3 scripts/validate.py --alis-root /path/to/Alis
```

You can also invoke `make test ALIS_ROOT=/path/to/Alis` (optionally with `ALIS_INTERGRATION_ROOT=/path/to/Alis-Intergration`). Supported flags:

- `--alis-intergration-root <path>` — optional pinned `Alis-Intergration` checkout for integration tests (auto-detected from sibling `../Alis-Intergration` when omitted)
- `--require-clean` — require exact committed source across all validated repositories
- `--fast` — skip private Wayland fixtures and long hover calibration
- `--only <check> ...` — run focused checks during development (e.g. `"Rust behavior/protocol tests"`, `test-aqua-round2-hardening.py`, `test-aqua-http-mcp-rag-polish.py`, `test-aqua-hermes-evolution-and-modular.py`, `test-wave-l-companion.py`)
- `--list` — list planned Rust, Node `.cjs`, Python, private Wayland, and `qmlformat` checks without executing them
- `--json <path>` — write structured PASS/FAIL/SKIP receipts to a JSON report
- `--color` / `--no-color` — control ANSI output formatting

The validator assembles an isolated host overlay for shared Alis dependencies, runs `cargo test --locked --offline --workspace` against `native/Cargo.toml`, checks all product QML syntax with `qmlformat`, uses fake providers/model servers, prints all repository revisions, and separately reports skipped environment checks. It never installs into the live desktop, calls a live model, or writes to a real user Vault or journal.

## Key Regression Suites

- `Rust behavior/protocol tests` — Rust `alis-companiond` unit tests (`lib.rs` overdue `Settle`/`BlinkOpen` on `EndIntent`, `pocket.rs` concurrent store creation & symlinked WAL/SHM sidecar rejection, `daemon_client.rs` non-keepalive classification, 4 MiB line cap, & `daemon_timeout`/`daemon_stream_interrupted` cancellation)
- `test-aqua-round2-hardening.py` — Round 2 security, concurrency, and durability matrix (`permission_store` ID revocation & legacy cleanup, `agent_intent._ATTACHMENT_CACHE` isolation, wrapper-peeling `sandbox_runner.check_dangerous_command`, sudo forbidden-path & `0o600` temp payload, rich-doc binary rollback, atomic whole-line unified-diff patching, `lmstudio_watchdog` `argv[0]` guard, `desktop_control` protected services & prompt-language TTS unit distillation, `tts_stream_player` binary UTF-8 seek, Cloud Anthropic/Gemini deep thinking & carry-buffer `<think>` filter, per-corpus `rag_store` FTS5, concurrent `nexus_rag` `BEGIN IMMEDIATE` sync & `pocket.py` store creation, `history_store` immediate FTS purge & NFD excerpts, `run_store` batching, `cdp_client` frame caps, `web_tools` pinned handlers, and `a2ui` `revealFile` validation)
- `test-aqua-hermes-evolution-and-modular.py` — closed-loop auto-skill proposals (`skill_store.py`), confirmation-gated User Profile (`user_profile_store.py`), modular `agent_*.py` runtime delegation, and 3-way 43-module `_CORE_MTIME_FILES` / `CORE_MTIME_FILES` parity
- `test-aqua-http-mcp-rag-polish.py` — actionable HTTP/LM Studio error extraction (`AiHttpErrorHelper.js`), live npm `dist-tags` / PyPI MCP checks & isolated prefix upgrades, and Domain/Nexus RAG refresh
- `test-wave-l-companion.py` / `test-wave-n-companion.py` / `test-aqua-swarm-ui-and-board.py` — Wave L/M/N security, PTY shell, `Alis Files` bridge, Zen WAL/LIKE, routine permissions, standalone `/swarm`, and QML contracts

## Installer, Attribution & Authoring Utilities

- **Installer (`scripts/install.py`)**: Stages SHA-256 verified immutable releases of product files only (`make install` builds `alis-companiond` and runs `python3 scripts/install.py install`; pass `--allow-dirty` when verifying uncommitted local changes, or run `make uninstall` / `python3 scripts/install.py uninstall`; apply via `alis ipc alisCompanion refresh` or restarting `alis.service`).
- **Commit Attribution (`scripts/verify-commit-attribution.py`)**: Verifies human-only `Author` and `Committer` attribution and zero AI/bot `Co-Authored-By:` trailers across `@{u}..HEAD` (also enforced via `.githooks/`).
- **3D & Motion Authoring**: `aqua-author-motion.py`, `companion-author-models.py`, `companion-export-cowork-native.py`, and the Blender verification/preview tools own the authoring workflow. Original private diagnostic, receipt, and qualification tools are retained for historical continuity; their source SHA/path guards remain authoritative and they are not automatic acceptance gates for `Alis-Companion`.
