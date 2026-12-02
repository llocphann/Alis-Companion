---
name: desktop-organizer
description: Audit ~/Downloads and ~/Desktop folders, group files by extension/age/size, and propose safe cleanup or organization.
category: productivity
version: 1.0.0
triggers: ["desktop-organizer", "don dep downloads", "dọn dẹp downloads", "sap xep file", "sắp xếp file", "organize downloads", "clean desktop"]
---

# Desktop Organizer Skill

Use this skill when the user wants to inspect, categorize, or organize cluttered files in `~/Downloads`, `~/Desktop`, or a target workspace folder.

## Workflow
1. Check `alis_live_state(topic="files")` or call `alis_files` (`disk_usage`, `find_duplicates`, `list`, `search`) to scan `~/Downloads`, `~/Desktop`, or the current Alis Files folder.
2. Group items by category (Images, Videos, Archives, Documents, Code, Installers) and surface exact duplicates or top disk hogs cleanly.
3. For renames, preview with `alis_files(action="bulk_rename_preview", ...)` before applying with `bulk_rename_apply` or `batch_move` (both undoable via `alis_files(action="undo")`).
4. Ask for confirmation before trashing or moving user files.
