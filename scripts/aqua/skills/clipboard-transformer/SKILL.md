---
name: clipboard-transformer
description: Read Wayland clipboard content (`alis-native` / clipboard), inspect format (code, JSON, URL, logs), and clean, summarize, or translate it.
category: productivity
version: 1.1.0
triggers: ["clipboard-transformer", "xu ly clipboard", "xử lý clipboard", "dich clipboard", "dịch clipboard", "format clipboard", "explain clipboard"]
---

# Clipboard Transformer Skill

Use this skill when the user wants to inspect, format, summarize, translate, or debug whatever text, code, JSON, or file list is currently in their Wayland clipboard.

## Workflow
1. Read current clipboard contents via `desktop_control(action="clipboard_get")` or `companion-system.clipboard_read`.
2. Detect content type (stack trace, JSON/YAML, shell command, URL, file URI list, or prose) and perform the requested transformation or explanation.
3. Optionally copy the cleaned/transformed output back to the clipboard (`clipboard_set`) when requested.
