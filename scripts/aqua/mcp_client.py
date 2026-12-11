#!/usr/bin/env python3
"""Model Context Protocol (MCP) client, server registry, and built-in MCP server for Alis-Companion.

Supports:
- JSON-RPC 2.0 MCP protocol (`2024-11-05`) over `stdio`, `http`, and `builtin` transports.
- Standard `mcpServers` config compatibility (`~/.config/alis-companion/mcp.json` and
  `~/.local/state/alis-companion/mcp_servers.json`).
- Built-in `companion-system` MCP server providing desktop, system, clipboard, Pocket,
  and RAG tools/resources/prompts out of the box.
- Standalone stdio MCP server mode (`python3 mcp_client.py --stdio-server`) for testing
  and external MCP host integration.
"""
from __future__ import annotations
import json
import os
from pathlib import Path
import platform
import re
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

_THIS_DIR = str(Path(__file__).resolve().parent)
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)


MCP_PROTOCOL_VERSION = "2024-11-05"


class McpError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = str(code)
        self.message = str(message)


def _state_file() -> Path:
    base = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state"))
    folder = (base / "alis-companion").resolve()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    return folder / "mcp_servers.json"


def _config_mcp_file() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return (base / "alis-companion/mcp.json").resolve()


def _mcp_server_folder(name: str) -> Path:
    base = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state"))
    safe_name = "".join(c for c in str(name or "default") if c.isalnum() or c in "-_.") or "default"
    folder = (base / "alis-companion" / "mcp" / safe_name).resolve()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    return folder


_RETIRED_BUILTIN_SERVERS = frozenset({"companion-filesystem", "companion-git", "companion-rag"})

CURATED_SERVERS = [
    {
        "name": "computer-use-linux",
        "transport": "stdio",
        "ecosystem": "npm",
        "package": "@agent-sh/computer-use-linux",
        "command": "npx",
        "args": ["-y", "@agent-sh/computer-use-linux"],
        "url": "",
        "enabled": True,
        "builtin": False,
        "curated": True,
        "category": "eyes-hands",
        "role": "Desktop Eyes & Hands",
        "version": "0.7.64",
        "latestVersion": "0.7.64",
        "hasUpdate": False,
        "repoUrl": "https://github.com/agent-sh/computer-use-linux",
        "description": "Linux/Wayland/Niri desktop Eyes & Hands: screenshots, AT-SPI2 UI tree, mouse/keyboard & window control",
    },
    {
        "name": "playwright-mcp",
        "transport": "stdio",
        "ecosystem": "npm",
        "package": "@playwright/mcp",
        "command": "npx",
        "args": ["-y", "@playwright/mcp@latest"],
        "url": "",
        "enabled": True,
        "builtin": False,
        "curated": True,
        "category": "eyes-hands",
        "role": "Browser Eyes & Hands",
        "version": "0.0.86",
        "latestVersion": "0.0.86",
        "hasUpdate": False,
        "repoUrl": "https://github.com/microsoft/playwright-mcp",
        "description": "Official Playwright browser Eyes & Hands: accessibility snapshots, DOM navigation, click, type & screenshots",
    },
    {
        "name": "chrome-devtools-mcp",
        "transport": "stdio",
        "ecosystem": "npm",
        "package": "chrome-devtools-mcp",
        "command": "npx",
        "args": ["-y", "chrome-devtools-mcp@latest"],
        "url": "",
        "enabled": True,
        "builtin": False,
        "curated": True,
        "category": "eyes-hands",
        "role": "DevTools Eyes & Hands",
        "version": "1.16.0",
        "latestVersion": "1.16.0",
        "hasUpdate": False,
        "repoUrl": "https://github.com/ChromeDevTools/chrome-devtools-mcp",
        "description": "Chrome DevTools protocol MCP: live DOM inspection, network requests, console logs & JS evaluation",
    },
    {
        "name": "web-search-mcp",
        "transport": "stdio",
        "ecosystem": "pypi",
        "package": "duckduckgo-mcp-server",
        "command": "uvx",
        "args": ["duckduckgo-mcp-server"],
        "url": "",
        "enabled": True,
        "builtin": False,
        "curated": True,
        "category": "eyes",
        "role": "Web Search Eyes",
        "version": "0.7.0",
        "latestVersion": "0.7.0",
        "hasUpdate": False,
        "repoUrl": "https://github.com/nickclyde/duckduckgo-mcp-server",
        "description": "Live Web Search & Research Eyes: DuckDuckGo, Wikipedia, GitHub & SearXNG search without API keys",
    },
    {
        "name": "fetch-mcp",
        "transport": "stdio",
        "ecosystem": "pypi",
        "package": "mcp-server-fetch",
        "command": "uvx",
        "args": ["mcp-server-fetch"],
        "url": "",
        "enabled": True,
        "builtin": False,
        "curated": True,
        "category": "eyes",
        "role": "Web Reader Eyes",
        "version": "2026.12.5",
        "latestVersion": "2026.12.5",
        "hasUpdate": False,
        "repoUrl": "https://github.com/modelcontextprotocol/servers",
        "description": "Official MCP Web Reader Eyes: fetch any URL, strip ads/boilerplate, and extract clean Markdown & links",
    },
    {
        "name": "graphify-mcp",
        "transport": "stdio",
        "ecosystem": "pypi",
        "package": "graphifyy",
        "command": "graphify-mcp",
        "args": ["graphify-out/graph.json"],
        "url": "",
        "enabled": True,
        "builtin": False,
        "curated": True,
        "category": "eyes",
        "role": "Knowledge Graph Eyes",
        "version": "0.9.129",
        "latestVersion": "0.9.129",
        "hasUpdate": False,
        "repoUrl": "https://github.com/safishamsi/graphify",
        "description": "Graphify Knowledge Graph MCP: AST & semantic codebase graph, god nodes, community detection, shortest path & PR impact",
    },
    {
        "name": "desktop-commander",
        "transport": "stdio",
        "ecosystem": "npm",
        "package": "@wonderwhy-er/desktop-commander",
        "command": "npx",
        "args": ["-y", "@wonderwhy-er/desktop-commander@latest"],
        "url": "",
        "enabled": True,
        "builtin": False,
        "curated": True,
        "category": "hands",
        "role": "Terminal & Files Hands",
        "version": "0.3.5",
        "latestVersion": "0.3.5",
        "hasUpdate": False,
        "repoUrl": "https://github.com/wonderwhy-er/DesktopCommanderMCP",
        "description": "System & terminal Hands: background process management, surgical file block edits & command execution",
    },
    {
        "name": "git-mcp",
        "transport": "stdio",
        "ecosystem": "pypi",
        "package": "mcp-server-git",
        "command": "uvx",
        "args": ["mcp-server-git"],
        "url": "",
        "enabled": True,
        "builtin": False,
        "curated": True,
        "category": "hands",
        "role": "Git Repo Hands",
        "version": "2026.12.5",
        "latestVersion": "2026.12.5",
        "hasUpdate": False,
        "repoUrl": "https://github.com/modelcontextprotocol/servers",
        "description": "Official Git MCP Hands: inspect status, diffs, commit history, branches & staging across local repositories",
    },
    {
        "name": "sqlite-mcp",
        "transport": "stdio",
        "ecosystem": "pypi",
        "package": "mcp-server-sqlite",
        "command": "uvx",
        "args": ["mcp-server-sqlite"],
        "url": "",
        "enabled": True,
        "builtin": False,
        "curated": True,
        "category": "eyes",
        "role": "SQLite Data Eyes",
        "version": "2025.4.25",
        "latestVersion": "2025.4.25",
        "hasUpdate": False,
        "repoUrl": "https://github.com/modelcontextprotocol/servers",
        "description": "Local SQLite Data Eyes: inspect database schemas, list tables, and run safe read-only SQL queries on local DBs",
    },
    {
        "name": "pipewire-mpris-mcp",
        "transport": "builtin",
        "ecosystem": "builtin",
        "package": "alis-companion/pipewire-mpris",
        "command": "",
        "args": [],
        "url": "",
        "enabled": True,
        "builtin": True,
        "curated": True,
        "category": "hands",
        "role": "Audio, Media & Clipboard Hands",
        "version": "1.0.0",
        "latestVersion": "1.0.0",
        "hasUpdate": False,
        "repoUrl": "https://github.com/llocphann/Alis-Companion",
        "description": "Linux PipeWire, MPRIS & Wayland Clipboard Hands: control media players, audio volume, screen brightness & clipboard",
    },
    {
        "name": "companion-system",
        "transport": "builtin",
        "ecosystem": "builtin",
        "package": "alis-companion/system",
        "command": "",
        "args": [],
        "url": "",
        "enabled": True,
        "builtin": True,
        "curated": True,
        "category": "system",
        "role": "Core System MCP",
        "version": "1.1.0",
        "latestVersion": "1.1.0",
        "hasUpdate": False,
        "repoUrl": "https://github.com/llocphann/Alis-Companion",
        "description": "Built-in Alis-Companion system health, clipboard, AquaPocket & RAG MCP server",
    },
]

CURATED_SERVER_MAP = {s["name"]: s for s in CURATED_SERVERS}
_RETIRED_CURATED_PACKAGES = {
    "@nickclyde/duckduckgo-mcp-server",
    "@modelcontextprotocol/server-fetch",
    "@modelcontextprotocol/server-git",
    "@modelcontextprotocol/server-sqlite",
}
_VERIFIED_UPDATE_MODES = {
    "npm_install",
    "uv_tool",
    "pip_uv_venv",
    "pip_venv",
    "builtin",
    "remote_endpoint",
    "offline_manifest",
}
BUILTIN_SERVER = CURATED_SERVER_MAP["companion-system"]

BUILTIN_TOOLS = [
    {
        "server": "companion-system",
        "name": "system_info",
        "description": "Get Linux system health: OS, kernel, CPU load, RAM usage, disk space, and battery status.",
        "inputSchema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "server": "companion-system",
        "name": "active_window",
        "description": "Inspect the currently focused Niri/Wayland window and application metadata.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "allowScreenshot": {"type": "boolean"},
            },
        },
    },
    {
        "server": "companion-system",
        "name": "clipboard_read",
        "description": "Read current desktop clipboard text safely (bounded to 2000 characters).",
        "inputSchema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "server": "companion-system",
        "name": "rag_search",
        "description": "Search Companion RAG knowledge base and return grounded snippets with citations.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query"},
                "page": {"type": "integer", "description": "Result page (default 1)"},
            },
            "required": ["query"],
        },
    },
    {
        "server": "companion-system",
        "name": "pocket_list",
        "description": "List files and metadata references currently stored in AquaPocket.",
        "inputSchema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "server": "companion-system",
        "name": "desktop_action",
        "description": "Control desktop windows, workspaces, applications, audio volume, screen brightness, media playback, clipboard, and desktop notifications.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": [
                        "list_windows",
                        "focus_window",
                        "close_window",
                        "switch_workspace",
                        "launch_app",
                        "volume",
                        "brightness",
                        "media",
                        "clipboard_get",
                        "clipboard_set",
                        "notify",
                    ],
                },
                "target": {"type": "string"},
                "value": {"type": "string"},
            },
            "required": ["action"],
        },
    },
    {
        "server": "companion-system",
        "name": "process_list",
        "description": "List top CPU/RAM processes, search running processes by name, or terminate a process by PID.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["list", "search", "kill"]},
                "query": {"type": "string"},
                "pid": {"type": "integer"},
                "signal": {"type": "string"},
            },
        },
    },
    {
        "server": "companion-system",
        "name": "git_status",
        "description": "Inspect Git repository status, branch, recent commits, or diff in a workspace.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["status", "log", "diff", "branch"]},
                "workspace": {"type": "string"},
                "args": {"type": "string"},
            },
        },
    },
    {
        "server": "companion-system",
        "name": "shell_exec",
        "description": "Execute a shell command in the user session within a workspace directory.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "command": {"type": "string"},
                "cwd": {"type": "string"},
            },
            "required": ["command"],
        },
    },
]

CURATED_TOOLS = {
    "computer-use-linux": [
        {
            "server": "computer-use-linux",
            "name": "screenshot",
            "description": "Capture the active Wayland/Niri window or desktop screen and extract structured visual context.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "allowScreenshot": {"type": "boolean", "description": "Capture screen pixels (default true)"},
                    "annotateSom": {"type": "boolean", "description": "Draw Set-of-Mark ([1], [2]) bounding boxes on screenshot"},
                    "som": {"type": "boolean", "description": "Alias for annotateSom"},
                },
            },
        },
        {
            "server": "computer-use-linux",
            "name": "som_screenshot",
            "description": "Capture an annotated Set-of-Mark ([1], [2], ...) screenshot with AT-SPI2 semantic bounding boxes.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "previousWindowId": {"type": "integer"},
                },
            },
        },
        {
            "server": "computer-use-linux",
            "name": "get_accessibility_tree",
            "description": "Read the focused Linux/Wayland window metadata, headings, and AT-SPI2 UI accessibility tree with Set-of-Mark ([1], [2]) bounding boxes.",
            "inputSchema": {
                "type": "object",
                "properties": {},
            },
        },
        {
            "server": "computer-use-linux",
            "name": "mouse_click",
            "description": "Click mouse button at desktop coordinates (x, y) or by AT-SPI semantic ref (@e1) / Set-of-Mark (markId / element).",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "x": {"type": "integer"},
                    "y": {"type": "integer"},
                    "ref": {"type": "string", "description": "Semantic AT-SPI element reference (e.g. @e1, @e2)"},
                    "markId": {"type": "integer", "description": "Set-of-Mark element ID (e.g. 1 for [1])"},
                    "element": {"type": "string", "description": "Semantic AT-SPI element name or label"},
                    "role": {"type": "string", "description": "Optional AT-SPI role filter (e.g. push button, entry)"},
                    "button": {"type": "string", "enum": ["left", "right", "middle"]},
                    "targetWindowId": {"type": "integer"},
                },
            },
        },
        {
            "server": "computer-use-linux",
            "name": "som_click",
            "description": "Click a UI element grounded by its semantic ref (@e1, @e2), Set-of-Mark badge ([1], [2], ...), or AT-SPI label/role.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "ref": {"type": "string", "description": "Semantic AT-SPI element reference (e.g. @e1, @e2)"},
                    "markId": {"type": "integer", "description": "Set-of-Mark number (1, 2, ...)"},
                    "element": {"type": "string", "description": "Semantic element name or [markId]"},
                    "role": {"type": "string"},
                    "button": {"type": "string", "enum": ["left", "right", "middle"]},
                    "targetWindowId": {"type": "integer"},
                },
            },
        },
        {
            "server": "computer-use-linux",
            "name": "mouse_move",
            "description": "Move pointer to desktop coordinates (x, y) or semantic ref (@e1).",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "x": {"type": "integer"},
                    "y": {"type": "integer"},
                    "ref": {"type": "string", "description": "Semantic AT-SPI element reference (e.g. @e1, @e2)"},
                },
                "required": ["x", "y"],
            },
        },
        {
            "server": "computer-use-linux",
            "name": "mouse_scroll",
            "description": "Scroll pointer wheel vertically or horizontally (optionally after moving to x, y or ref).",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "x": {"type": "integer"},
                    "y": {"type": "integer"},
                    "delta": {"type": "integer", "description": "Discrete scroll steps (negative up/left, positive down/right)"},
                    "axis": {"type": "string", "enum": ["vertical", "horizontal"]},
                    "ref": {"type": "string"},
                    "markId": {"type": "integer"},
                    "element": {"type": "string"},
                    "role": {"type": "string"},
                    "targetWindowId": {"type": "integer"},
                },
            },
        },
        {
            "server": "computer-use-linux",
            "name": "mouse_drag",
            "description": "Press, drag smoothly, and release pointer from (x, y) to (x2, y2).",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "x": {"type": "integer"},
                    "y": {"type": "integer"},
                    "x2": {"type": "integer"},
                    "y2": {"type": "integer"},
                    "button": {"type": "string", "enum": ["left", "right", "middle"]},
                    "steps": {"type": "integer"},
                    "ref": {"type": "string"},
                    "markId": {"type": "integer"},
                    "element": {"type": "string"},
                    "role": {"type": "string"},
                    "targetWindowId": {"type": "integer"},
                },
                "required": ["x2", "y2"],
            },
        },
        {
            "server": "computer-use-linux",
            "name": "type_text",
            "description": "Type or fill text into an editable AT-SPI element (@e2) or focused Wayland window.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "ref": {"type": "string", "description": "Semantic AT-SPI element reference (e.g. @e1, @e2)"},
                    "markId": {"type": "integer"},
                    "element": {"type": "string"},
                    "role": {"type": "string"},
                    "targetWindowId": {"type": "integer"},
                },
                "required": ["text"],
            },
        },
        {
            "server": "computer-use-linux",
            "name": "key_press",
            "description": "Press a key or keyboard shortcut (e.g. Return, Escape, ctrl+c) in the focused window.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "key": {"type": "string"},
                    "targetWindowId": {"type": "integer"},
                },
                "required": ["key"],
            },
        },
        {
            "server": "computer-use-linux",
            "name": "window_action",
            "description": "Manage Wayland/Niri windows, columns, workspaces, and applications.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": [
                            "list_windows",
                            "focus_window",
                            "close_window",
                            "switch_workspace",
                            "move_window_to_workspace",
                            "consume_or_expel_window",
                            "consume_window_into_column",
                            "expel_window_from_column",
                            "set_column_width",
                            "set_window_height",
                            "fullscreen_window",
                            "toggle_window_floating",
                            "center_column",
                            "maximize_column",
                            "expand_column_to_available_width",
                            "launch_app",
                        ],
                    },
                    "target": {"type": "string"},
                    "value": {"type": "string"},
                },
                "required": ["action"],
            },
        },
    ],
    "playwright-mcp": [
        {
            "server": "playwright-mcp",
            "name": "browser_snapshot",
            "description": "Capture accessibility tree and interactive DOM snapshot ([e1], [e2] refs) of a web page URL or HTML.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "Target URL or HTML to inspect"},
                },
            },
        },
        {
            "server": "playwright-mcp",
            "name": "browser_navigate",
            "description": "Navigate browser context to a URL and return page title, readable excerpt, and interactive DOM [e1] refs.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "url": {"type": "string"},
                },
                "required": ["url"],
            },
        },
        {
            "server": "playwright-mcp",
            "name": "browser_click",
            "description": "Click an element on the page by accessibility ref ([e1], e2), label, or CSS selector.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "element": {"type": "string"},
                    "ref": {"type": "string"},
                    "url": {"type": "string"},
                },
            },
        },
        {
            "server": "playwright-mcp",
            "name": "browser_type",
            "description": "Type text into an editable web element by ref ([e1], e2) or CSS selector.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "element": {"type": "string"},
                    "ref": {"type": "string"},
                    "text": {"type": "string"},
                    "url": {"type": "string"},
                },
                "required": ["text"],
            },
        },
        {
            "server": "playwright-mcp",
            "name": "browser_fill",
            "description": "Fill a form input or textarea by ref ([e1], e2), name, or CSS selector.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "element": {"type": "string"},
                    "ref": {"type": "string"},
                    "value": {"type": "string"},
                    "url": {"type": "string"},
                },
                "required": ["value"],
            },
        },
        {
            "server": "playwright-mcp",
            "name": "browser_select",
            "description": "Select an option in a <select> combobox by ref ([e1], e2) or CSS selector.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "element": {"type": "string"},
                    "ref": {"type": "string"},
                    "value": {"type": "string"},
                    "url": {"type": "string"},
                },
                "required": ["value"],
            },
        },
        {
            "server": "playwright-mcp",
            "name": "browser_open",
            "description": "Open a URL or search query directly in the user's default browser (e.g. Zen Browser).",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "target": {"type": "string", "description": "URL or search query"},
                    "engine": {"type": "string", "enum": ["google", "duckduckgo", "youtube", "github", "wikipedia"]},
                },
                "required": ["target"],
            },
        },
        {
            "server": "playwright-mcp",
            "name": "browser_search",
            "description": "Search via browser and return top live web results.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "engine": {"type": "string"},
                    "openBrowser": {"type": "boolean"},
                },
                "required": ["query"],
            },
        },
    ],
    "web-search-mcp": [
        {
            "server": "web-search-mcp",
            "name": "web_search",
            "description": "Search the web (DuckDuckGo, Wikipedia, GitHub, SearXNG) and return titles, URLs, and snippets.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search query"},
                    "maxResults": {"type": "integer", "description": "Max results (1-10)"},
                    "engine": {"type": "string", "enum": ["auto", "duckduckgo", "wikipedia", "github"]},
                },
                "required": ["query"],
            },
        },
        {
            "server": "web-search-mcp",
            "name": "github_search",
            "description": "Search GitHub repositories by keyword/topic and return stars, language, and repo URLs.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "maxResults": {"type": "integer"},
                },
                "required": ["query"],
            },
        },
        {
            "server": "web-search-mcp",
            "name": "wikipedia_search",
            "description": "Search Wikipedia (Vietnamese & English) and return article summaries and URLs.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "maxResults": {"type": "integer"},
                },
                "required": ["query"],
            },
        },
    ],
    "fetch-mcp": [
        {
            "server": "fetch-mcp",
            "name": "fetch_url",
            "description": "Fetch any web URL, strip ads/scripts, and extract clean readable text, headings, and links.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "url": {"type": "string"},
                    "maxChars": {"type": "integer"},
                },
                "required": ["url"],
            },
        },
        {
            "server": "fetch-mcp",
            "name": "extract_links",
            "description": "Extract hyperlinks and anchor text from a web page URL.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "url": {"type": "string"},
                },
                "required": ["url"],
            },
        },
    ],
    "chrome-devtools-mcp": [
        {
            "server": "chrome-devtools-mcp",
            "name": "inspect_dom",
            "description": "Inspect live DOM structure and metadata via Chrome DevTools MCP.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "url": {"type": "string"},
                    "selector": {"type": "string"},
                },
            },
        },
        {
            "server": "chrome-devtools-mcp",
            "name": "list_network_requests",
            "description": "Inspect network request status and headers for a target URL.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "url": {"type": "string"},
                },
            },
        },
        {
            "server": "chrome-devtools-mcp",
            "name": "evaluate_script",
            "description": "Evaluate a diagnostic expression in the DevTools context.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "expression": {"type": "string"},
                },
                "required": ["expression"],
            },
        },
    ],
    "desktop-commander": [
        {
            "server": "desktop-commander",
            "name": "execute_command",
            "description": "Execute a terminal command in a workspace directory.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "command": {"type": "string"},
                    "cwd": {"type": "string"},
                },
                "required": ["command"],
            },
        },
        {
            "server": "desktop-commander",
            "name": "list_processes",
            "description": "List or manage running OS processes.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["list", "search", "kill"]},
                    "query": {"type": "string"},
                    "pid": {"type": "integer"},
                },
            },
        },
        {
            "server": "desktop-commander",
            "name": "read_file_excerpt",
            "description": "Read a bounded excerpt from a local file.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                },
                "required": ["path"],
            },
        },
    ],
    "git-mcp": [
        {
            "server": "git-mcp",
            "name": "git_status",
            "description": "Show the working tree status of a local Git repository.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "repo_path": {"type": "string", "description": "Path to Git repository"},
                },
            },
        },
        {
            "server": "git-mcp",
            "name": "git_diff",
            "description": "Show unstaged or staged changes in a local Git repository.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "repo_path": {"type": "string"},
                    "target": {"type": "string"},
                },
            },
        },
        {
            "server": "git-mcp",
            "name": "git_log",
            "description": "Show recent commit logs in a local Git repository.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "repo_path": {"type": "string"},
                    "max_count": {"type": "integer"},
                },
            },
        },
        {
            "server": "git-mcp",
            "name": "git_branch",
            "description": "List branches in a local Git repository.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "repo_path": {"type": "string"},
                },
            },
        },
    ],
    "sqlite-mcp": [
        {
            "server": "sqlite-mcp",
            "name": "list_tables",
            "description": "List all tables in a local SQLite database file.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "db_path": {"type": "string", "description": "Path to .sqlite / .db file"},
                },
            },
        },
        {
            "server": "sqlite-mcp",
            "name": "describe_table",
            "description": "Inspect column schema of a table in a local SQLite database.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "db_path": {"type": "string"},
                    "table_name": {"type": "string"},
                },
                "required": ["table_name"],
            },
        },
        {
            "server": "sqlite-mcp",
            "name": "read_query",
            "description": "Execute a safe read-only SELECT query on a local SQLite database.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "db_path": {"type": "string"},
                    "query": {"type": "string", "description": "SELECT SQL query"},
                },
                "required": ["query"],
            },
        },
    ],
    "pipewire-mpris-mcp": [
        {
            "server": "pipewire-mpris-mcp",
            "name": "media_control",
            "description": "Control Linux MPRIS media players (status, play_pause, next, previous).",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["status", "play_pause", "next", "previous"]},
                },
            },
        },
        {
            "server": "pipewire-mpris-mcp",
            "name": "audio_volume",
            "description": "Get or adjust PipeWire/PulseAudio volume (get, up, down, set, mute).",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["get", "up", "down", "set", "mute"]},
                    "value": {"type": "string"},
                },
            },
        },
        {
            "server": "pipewire-mpris-mcp",
            "name": "clipboard_inspect",
            "description": "Read or write Wayland/X11 clipboard content safely.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["read", "write"]},
                    "text": {"type": "string"},
                },
            },
        },
        {
            "server": "pipewire-mpris-mcp",
            "name": "voice_stt",
            "description": "Record or transcribe speech audio into text using local offline Whisper/PipeWire.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "audio_path": {"type": "string", "description": "Optional path to WAV/audio file"},
                    "duration_sec": {"type": "number", "description": "Recording duration in seconds"},
                    "lang": {"type": "string", "description": "Language code or auto"},
                },
            },
        },
        {
            "server": "pipewire-mpris-mcp",
            "name": "voice_tts",
            "description": "Synthesize text into local speech audio using the fixed multilingual neural voice (edge-tts en-US-AvaMultilingualNeural).",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "Text to speak aloud"},
                    "voice": {"type": "string", "description": "Optional voice override (canonical default: en-US-AvaMultilingualNeural)"},
                    "out_path": {"type": "string", "description": "Optional output WAV file path"},
                },
                "required": ["text"],
            },
        },
        {
            "server": "pipewire-mpris-mcp",
            "name": "voice_status",
            "description": "Inspect available local Voice STT/TTS backends (Whisper, edge-tts en-US-AvaMultilingualNeural, PipeWire).",
            "inputSchema": {
                "type": "object",
                "properties": {},
            },
        },
    ],
    "graphify-mcp": [
        {
            "server": "graphify-mcp",
            "name": "query_graph",
            "description": "Search the knowledge graph using BFS or DFS traversal starting from nodes matching a question or keywords.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "question": {"type": "string", "description": "Natural language question or keyword query"},
                    "mode": {"type": "string", "enum": ["bfs", "dfs"], "description": "bfs for broad context, dfs to trace a specific path"},
                    "depth": {"type": "integer", "description": "Max traversal hops (1-6, default 3)"},
                    "token_budget": {"type": "integer", "description": "Approximate max output tokens (default 2000)"},
                    "project_path": {"type": "string", "description": "Optional project root directory containing graphify-out/"},
                },
                "required": ["question"],
            },
        },
        {
            "server": "graphify-mcp",
            "name": "get_node",
            "description": "Get full details for a single node by label or ID — file Type, source location, community, and all direct edges.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "label": {"type": "string", "description": "Node label or ID to look up"},
                    "project_path": {"type": "string", "description": "Optional project root directory"},
                },
                "required": ["label"],
            },
        },
        {
            "server": "graphify-mcp",
            "name": "get_neighbors",
            "description": "List all direct neighbors of a node with edge relations and confidence scores.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "label": {"type": "string", "description": "Node label or ID"},
                    "relation_filter": {"type": "string", "description": "Optional relation string to filter edges by (e.g. 'calls', 'implements')"},
                    "project_path": {"type": "string", "description": "Optional project root directory"},
                },
                "required": ["label"],
            },
        },
        {
            "server": "graphify-mcp",
            "name": "get_community",
            "description": "Get all nodes belonging to a community by community ID (0-indexed).",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "community_id": {"type": "integer", "description": "0-indexed community number"},
                    "project_path": {"type": "string", "description": "Optional project root directory"},
                },
                "required": ["community_id"],
            },
        },
        {
            "server": "graphify-mcp",
            "name": "god_nodes",
            "description": "List the most connected hub nodes in the graph — the core architectural abstractions everything routes through.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "top_n": {"type": "integer", "description": "Number of god nodes to return (default 10)"},
                    "project_path": {"type": "string", "description": "Optional project root directory"},
                },
            },
        },
        {
            "server": "graphify-mcp",
            "name": "graph_stats",
            "description": "Return summary statistics: node count, edge count, community count, and confidence breakdown (% EXTRACTED / INFERRED / AMBIGUOUS).",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "project_path": {"type": "string", "description": "Optional project root directory"},
                },
            },
        },
        {
            "server": "graphify-mcp",
            "name": "shortest_path",
            "description": "Find the shortest path between two concepts in the knowledge graph, showing every hop with relation and confidence.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "source": {"type": "string", "description": "Starting node label or keyword"},
                    "target": {"type": "string", "description": "Target node label or keyword"},
                    "max_hops": {"type": "integer", "description": "Max hops to search (default 8)"},
                    "project_path": {"type": "string", "description": "Optional project root directory"},
                },
                "required": ["source", "target"],
            },
        },
        {
            "server": "graphify-mcp",
            "name": "list_prs",
            "description": "List open pull requests from GitHub for this repo, enriched with graph metadata.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "limit": {"type": "integer", "description": "Max PRs to return (default 20)"},
                    "project_path": {"type": "string", "description": "Optional project root directory"},
                },
            },
        },
        {
            "server": "graphify-mcp",
            "name": "get_pr_impact",
            "description": "Analyze the blast radius of a single pull request against the knowledge graph.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "pr_number": {"type": "integer", "description": "GitHub PR number"},
                    "project_path": {"type": "string", "description": "Optional project root directory"},
                },
                "required": ["pr_number"],
            },
        },
        {
            "server": "graphify-mcp",
            "name": "triage_prs",
            "description": "Triage all open PRs at once: rank by risk/blast radius and detect inter-PR conflicts.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "limit": {"type": "integer", "description": "Max open PRs to inspect (default 20)"},
                    "project_path": {"type": "string", "description": "Optional project root directory"},
                },
            },
        },
    ],
    "companion-system": BUILTIN_TOOLS,
}

BUILTIN_RESOURCES = [
    {
        "server": "companion-system",
        "uri": "companion://system/overview",
        "name": "System Overview",
        "mimeType": "application/json",
        "description": "Live OS, memory, disk, load average, and battery snapshot.",
    },
    {
        "server": "companion-system",
        "uri": "companion://pocket/items",
        "name": "AquaPocket Items",
        "mimeType": "application/json",
        "description": "Metadata references pinned in AquaPocket.",
    },
    {
        "server": "companion-system",
        "uri": "companion://rag/sources",
        "name": "RAG Knowledge Sources",
        "mimeType": "application/json",
        "description": "Configured RAG folders and files.",
    },
]

BUILTIN_PROMPTS = [
    {
        "server": "companion-system",
        "name": "daily-briefing",
        "description": "Summarize current system state, Pocket files, and RAG knowledge sources.",
        "arguments": [],
    },
]



def _collect_system_info() -> dict:
    info = {
        "os": f"{platform.system()} {platform.release()}",
        "hostname": platform.node(),
        "arch": platform.machine(),
    }
    try:
        load1, load5, load15 = os.getloadavg()
        info["loadAvg"] = f"{load1:.2f}, {load5:.2f}, {load15:.2f}"
    except OSError:
        info["loadAvg"] = "unavailable"
    try:
        meminfo = {}
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meminfo[k.strip()] = int(v.strip().split()[0])
        total_mb = meminfo.get("MemTotal", 0) // 1024
        avail_mb = meminfo.get("MemAvailable", 0) // 1024
        used_mb = max(0, total_mb - avail_mb)
        info["memory"] = f"{used_mb} MiB / {total_mb} MiB"
    except Exception:
        info["memory"] = "unavailable"
    try:
        usage = shutil.disk_usage(str(Path.home()))
        free_gb = usage.free / (1024 ** 3)
        total_gb = usage.total / (1024 ** 3)
        info["diskHome"] = f"{free_gb:.1f} GiB free / {total_gb:.1f} GiB total"
    except Exception:
        info["diskHome"] = "unavailable"
    try:
        bats = sorted(Path("/sys/class/power_supply").glob("BAT*"))
        if bats:
            cap = (bats[0] / "capacity").read_text(encoding="utf-8").strip()
            status = (bats[0] / "status").read_text(encoding="utf-8").strip()
            info["battery"] = f"{cap}% ({status})"
    except Exception:
        pass
    return info


def _execute_builtin_tool(tool_name: str, arguments: dict, companion_root: Path | None = None) -> dict:
    comp_root = companion_root or Path(__file__).resolve().parents[2]
    if tool_name == "system_info":
        sys_info = _collect_system_info()
        text = "\n".join(f"- {k}: {v}" for k, v in sys_info.items())
        return {
            "server": "companion-system",
            "tool": tool_name,
            "isError": False,
            "content": [{"type": "text", "text": text}],
            "structured": sys_info,
        }
    if tool_name == "active_window":
        from screen_context import observe_active_window
        allow_ss = arguments.get("allowScreenshot") is not False
        obs = observe_active_window(allow_screenshot=allow_ss)
        lines = obs.get("headings", [])[:12]
        text = f"Window: {obs.get('packageId', 'desktop')} ({obs.get('version', 'metadata')})\n" + "\n".join(f"- {ln}" for ln in lines)
        return {
            "server": "companion-system",
            "tool": tool_name,
            "isError": False,
            "content": [{"type": "text", "text": text.strip()}],
            "structured": obs,
        }
    if tool_name == "clipboard_read":
        clip_text = ""
        clip_ready = False
        try:
            import native_host_bridge

            ok, pasted = native_host_bridge.clipboard_paste()
            if ok:
                clip_text = pasted[:2000]
                clip_ready = True
        except Exception:
            pass
        if not clip_ready and shutil.which("wl-paste"):
            try:
                proc = subprocess.run(
                    ["wl-paste", "--no-newline"],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    timeout=1.5,
                    check=False,
                )
                if proc.returncode == 0:
                    clip_text = proc.stdout.decode("utf-8", errors="replace")[:2000]
            except Exception:
                pass
        elif not clip_ready and shutil.which("xclip"):
            try:
                proc = subprocess.run(
                    ["xclip", "-o", "-selection", "clipboard"],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    timeout=1.5,
                    check=False,
                )
                if proc.returncode == 0:
                    clip_text = proc.stdout.decode("utf-8", errors="replace")[:2000]
            except Exception:
                pass
        return {
            "server": "companion-system",
            "tool": tool_name,
            "isError": False,
            "content": [{"type": "text", "text": clip_text or "(clipboard is empty or unavailable)"}],
        }
    if tool_name == "rag_search":
        from code_tools import retrieve_rag
        query = str(arguments.get("query") or "").strip()
        if not query:
            raise McpError("invalid_arguments", "rag_search requires a non-empty 'query' argument.")
        page = int(arguments.get("page") or 1)
        rag = retrieve_rag(query, companion_root=comp_root, page=page, page_size=3)
        text = "\n".join(rag["snippets"]) if rag["snippets"] else "No matching RAG snippets found."
        return {
            "server": "companion-system",
            "tool": tool_name,
            "isError": False,
            "content": [{"type": "text", "text": text}],
            "structured": rag,
        }
    if tool_name == "pocket_list":
        import pocket as pocket_store
        state = pocket_store.dispatch({"version": 1, "consent": True, "action": "list"})
        items = state.get("items", [])
        text = (
            "\n".join(f"- {i['name']} ({i['path']}, {i['size']} bytes)" for i in items[:20])
            if items
            else "AquaPocket is empty."
        )
        return {
            "server": "companion-system",
            "tool": tool_name,
            "isError": False,
            "content": [{"type": "text", "text": text}],
            "structured": {"items": items},
        }
    if tool_name == "desktop_action":
        import desktop_control
        act = str(arguments.get("action") or "list_windows").strip()
        target = str(arguments.get("target") or "").strip()
        val = str(arguments.get("value") or "").strip()
        try:
            res = desktop_control.manage_desktop(action=act, target=target, value=val)
        except desktop_control.DesktopControlError as exc:
            raise McpError(exc.code, exc.message) from exc
        text = res["summary"] + ("\n" + "\n".join(res.get("lines", [])) if res.get("lines") else "")
        return {
            "server": "companion-system",
            "tool": tool_name,
            "isError": False,
            "content": [{"type": "text", "text": text.strip()}],
            "structured": res,
        }
    if tool_name == "process_list":
        import desktop_control
        act = str(arguments.get("action") or "list").strip()
        query = str(arguments.get("query") or "").strip()
        pid = int(arguments.get("pid") or 0)
        sig = str(arguments.get("signal") or "TERM").strip()
        try:
            res = desktop_control.manage_processes(action=act, query=query, pid=pid, signal_name=sig)
        except desktop_control.DesktopControlError as exc:
            raise McpError(exc.code, exc.message) from exc
        text = res["summary"] + ("\n" + "\n".join(res.get("lines", [])) if res.get("lines") else "")
        return {
            "server": "companion-system",
            "tool": tool_name,
            "isError": False,
            "content": [{"type": "text", "text": text.strip()}],
            "structured": res,
        }
    if tool_name == "git_status":
        import desktop_control
        act = str(arguments.get("action") or "status").strip()
        ws = str(arguments.get("workspace") or Path.home()).strip()
        args_str = str(arguments.get("args") or "").strip()
        try:
            res = desktop_control.execute_git_task(workspace=ws, subaction=act, extra_args=args_str)
        except desktop_control.DesktopControlError as exc:
            raise McpError(exc.code, exc.message) from exc
        text = res["summary"] + ("\n" + "\n".join(res.get("lines", [])) if res.get("lines") else "")
        return {
            "server": "companion-system",
            "tool": tool_name,
            "isError": False,
            "content": [{"type": "text", "text": text.strip()}],
            "structured": res,
        }
    if tool_name == "shell_exec":
        from permission_store import check_permission
        from sandbox_runner import SandboxError, run_user_command
        cmd = str(arguments.get("command") or "").strip()
        cwd = str(arguments.get("cwd") or Path.home()).strip()
        if not cmd:
            raise McpError("invalid_arguments", "shell_exec requires a non-empty 'command' argument.")
        perm = check_permission("shell_run", target_path=cwd, source="agent_step")
        if not perm.get("allowed"):
            raise McpError("permission_denied", f"Shell execution blocked by permission store: {perm.get('reason')}")
        try:
            res = run_user_command(cmd, cwd, timeout_sec=15.0)
        except SandboxError as exc:
            raise McpError(exc.code, str(exc)) from exc
        text = f"exit={res['exitCode']}\n" + "\n".join(res.get("lines", []))
        return {
            "server": "companion-system",
            "tool": tool_name,
            "isError": res["exitCode"] != 0,
            "content": [{"type": "text", "text": text.strip()}],
            "structured": res,
        }
    raise McpError("tool_not_found", f"Unknown tool '{tool_name}' on server 'companion-system'.")


def _execute_curated_tool(
    server_name: str,
    tool_name: str,
    arguments: dict,
    companion_root: Path | None = None,
) -> dict:
    comp_root = companion_root or Path(__file__).resolve().parents[2]
    if server_name == "companion-system":
        return _execute_builtin_tool(tool_name, arguments, companion_root=comp_root)

    if server_name == "computer-use-linux":
        from screen_context import ScreenContextError, observe_active_window, perform_gui_action
        import desktop_control

        if tool_name in ("screenshot", "som_screenshot", "get_accessibility_tree", "accessibility_tree", "active_window"):
            allow_ss = (tool_name in ("screenshot", "som_screenshot")) and (arguments.get("allowScreenshot") is not False)
            annotate_som = bool(tool_name == "som_screenshot" or arguments.get("annotateSom", False) or arguments.get("som", False))
            obs = observe_active_window(
                allow_screenshot=allow_ss,
                previous_window_id=arguments.get("previousWindowId"),
                now_ms=arguments.get("nowMs"),
                capture_image=bool(arguments.get("captureImage", allow_ss)) or annotate_som,
                skip_ocr=bool(arguments.get("skipOcr", True)),
                annotate_som=annotate_som,
            )
            lines = list(obs.get("headings", [])[:12])
            elements = obs.get("elements") or obs.get("observation", {}).get("elements") or []
            if elements:
                for el in elements[:18]:
                    tag = el.get("tag") or f"[{el.get('markId', '?')}]"
                    ref_s = el.get("ref") or f"@e{el.get('markId', '?')}"
                    lines.append(
                        f"{ref_s} {tag} <{el.get('role', 'widget')}> \"{el.get('name', '')}\" "
                        f"@({el.get('x', 0)},{el.get('y', 0)} {el.get('width', 0)}x{el.get('height', 0)})"
                    )
            som_path = (
                obs.get("somImagePath")
                or obs.get("somScreenshotPath")
                or obs.get("observation", {}).get("somImagePath")
                or obs.get("observation", {}).get("somScreenshotPath")
                or ""
            )
            text = (
                f"Window: {obs.get('packageId', 'desktop')} (source={obs.get('observation', {}).get('source', obs.get('version', 'metadata'))})\n"
                + (f"SoM Annotated Screenshot: {som_path}\n" if som_path else "")
                + "\n".join(f"- {ln}" for ln in lines)
            )
            return {
                "server": server_name,
                "tool": tool_name,
                "isError": False,
                "content": [{"type": "text", "text": text.strip()}],
                "structured": obs,
            }
        if tool_name in ("mouse_click", "som_click", "atspi_action"):
            try:
                act_type = (
                    "atspi_action"
                    if tool_name == "atspi_action"
                    else ("som_click" if tool_name == "som_click" else "click")
                )
                res = perform_gui_action(
                    act_type,
                    target_window_id=arguments.get("targetWindowId"),
                    now_ms=arguments.get("nowMs"),
                    x=int(arguments["x"]) if arguments.get("x") is not None else None,
                    y=int(arguments["y"]) if arguments.get("y") is not None else None,
                    button=str(arguments.get("button") or "left"),
                    mark_id=arguments.get("markId") if arguments.get("markId") is not None else arguments.get("mark_id"),
                    element_name=str(arguments.get("element") or arguments.get("element_name") or arguments.get("elementQuery") or arguments.get("query") or ""),
                    role=str(arguments.get("role") or ""),
                    ref=str(arguments.get("ref") or ""),
                    allow_live_input=arguments.get("allowLiveInput"),
                    double=bool(arguments.get("double", False)),
                )
            except ScreenContextError as exc:
                raise McpError(exc.code, exc.message) from exc
            ok_res = bool(res.get("ok", True))
            resolved_el = res.get("resolvedElement")
            label_suffix = f" ({resolved_el.get('ref') or resolved_el.get('tag', '')} {resolved_el.get('name', '')})" if isinstance(resolved_el, dict) else ""
            out_txt = (
                f"Clicked {res.get('button', 'left')} at ({res.get('x', 0)}, {res.get('y', 0)}){label_suffix}"
                if ok_res
                else str(res.get("summary") or "GUI click failed")
            )
            return {
                "server": server_name,
                "tool": tool_name,
                "isError": not ok_res,
                "content": [{"type": "text", "text": out_txt}],
                "structured": res,
            }
        if tool_name == "mouse_move":
            try:
                res = perform_gui_action(
                    "move",
                    now_ms=arguments.get("nowMs"),
                    x=int(arguments["x"]) if arguments.get("x") is not None else None,
                    y=int(arguments["y"]) if arguments.get("y") is not None else None,
                    mark_id=arguments.get("markId") if arguments.get("markId") is not None else arguments.get("mark_id"),
                    element_name=str(arguments.get("element") or arguments.get("element_name") or arguments.get("elementQuery") or arguments.get("query") or ""),
                    role=str(arguments.get("role") or ""),
                    ref=str(arguments.get("ref") or ""),
                    allow_live_input=arguments.get("allowLiveInput"),
                )
            except ScreenContextError as exc:
                raise McpError(exc.code, exc.message) from exc
            ok_res = bool(res.get("ok", True))
            out_txt = (
                f"Moved cursor to ({res.get('x', 0)}, {res.get('y', 0)})"
                if ok_res
                else str(res.get("summary") or "Pointer move failed")
            )
            return {
                "server": server_name,
                "tool": tool_name,
                "isError": not ok_res,
                "content": [{"type": "text", "text": out_txt}],
                "structured": res,
            }
        if tool_name == "mouse_scroll":
            try:
                res = perform_gui_action(
                    "scroll",
                    target_window_id=arguments.get("targetWindowId"),
                    now_ms=arguments.get("nowMs"),
                    x=int(arguments["x"]) if arguments.get("x") is not None else None,
                    y=int(arguments["y"]) if arguments.get("y") is not None else None,
                    mark_id=arguments.get("markId") if arguments.get("markId") is not None else arguments.get("mark_id"),
                    element_name=str(arguments.get("element") or arguments.get("element_name") or arguments.get("elementQuery") or arguments.get("query") or ""),
                    role=str(arguments.get("role") or ""),
                    ref=str(arguments.get("ref") or ""),
                    allow_live_input=arguments.get("allowLiveInput"),
                    delta=int(arguments["delta"]) if arguments.get("delta") is not None else 3,
                    axis=str(arguments.get("axis") or "vertical"),
                )
            except ScreenContextError as exc:
                raise McpError(exc.code, exc.message) from exc
            ok_res = bool(res.get("ok", True))
            return {
                "server": server_name,
                "tool": tool_name,
                "isError": not ok_res,
                "content": [{"type": "text", "text": str(res.get("summary") or "Scrolled")}],
                "structured": res,
            }
        if tool_name == "mouse_drag":
            try:
                res = perform_gui_action(
                    "drag",
                    target_window_id=arguments.get("targetWindowId"),
                    now_ms=arguments.get("nowMs"),
                    x=int(arguments["x"]) if arguments.get("x") is not None else None,
                    y=int(arguments["y"]) if arguments.get("y") is not None else None,
                    x2=int(arguments["x2"]) if arguments.get("x2") is not None else None,
                    y2=int(arguments["y2"]) if arguments.get("y2") is not None else None,
                    button=str(arguments.get("button") or "left"),
                    steps=int(arguments["steps"]) if arguments.get("steps") is not None else 10,
                    mark_id=arguments.get("markId") if arguments.get("markId") is not None else arguments.get("mark_id"),
                    element_name=str(arguments.get("element") or arguments.get("element_name") or arguments.get("elementQuery") or arguments.get("query") or ""),
                    role=str(arguments.get("role") or ""),
                    ref=str(arguments.get("ref") or ""),
                    allow_live_input=arguments.get("allowLiveInput"),
                )
            except ScreenContextError as exc:
                raise McpError(exc.code, exc.message) from exc
            ok_res = bool(res.get("ok", True))
            return {
                "server": server_name,
                "tool": tool_name,
                "isError": not ok_res,
                "content": [{"type": "text", "text": str(res.get("summary") or "Dragged")}],
                "structured": res,
            }
        if tool_name in ("type_text", "fill", "set_text"):
            try:
                act_type = "fill" if tool_name == "fill" else ("set_text" if tool_name == "set_text" else "type")
                res = perform_gui_action(
                    act_type,
                    target_window_id=arguments.get("targetWindowId"),
                    now_ms=arguments.get("nowMs"),
                    text=str(arguments.get("text") or arguments.get("value") or ""),
                    mark_id=arguments.get("markId") if arguments.get("markId") is not None else arguments.get("mark_id"),
                    element_name=str(arguments.get("element") or arguments.get("element_name") or arguments.get("elementQuery") or arguments.get("query") or ""),
                    role=str(arguments.get("role") or ""),
                    ref=str(arguments.get("ref") or ""),
                    allow_live_input=arguments.get("allowLiveInput"),
                )
            except ScreenContextError as exc:
                raise McpError(exc.code, exc.message) from exc
            ok_res = bool(res.get("ok", True))
            return {
                "server": server_name,
                "tool": tool_name,
                "isError": not ok_res,
                "content": [{"type": "text", "text": str(res.get("summary") or f"Typed text ({res.get('textLength', 0)} chars) via {res.get('backend', 'wayland')}")}],
                "structured": res,
            }
        if tool_name == "focus_element":
            try:
                res = perform_gui_action(
                    "focus_element",
                    target_window_id=arguments.get("targetWindowId"),
                    now_ms=arguments.get("nowMs"),
                    mark_id=arguments.get("markId") if arguments.get("markId") is not None else arguments.get("mark_id"),
                    element_name=str(arguments.get("element") or arguments.get("element_name") or arguments.get("elementQuery") or arguments.get("query") or ""),
                    role=str(arguments.get("role") or ""),
                    ref=str(arguments.get("ref") or ""),
                    allow_live_input=arguments.get("allowLiveInput"),
                )
            except ScreenContextError as exc:
                raise McpError(exc.code, exc.message) from exc
            ok_res = bool(res.get("ok", True))
            return {
                "server": server_name,
                "tool": tool_name,
                "isError": not ok_res,
                "content": [{"type": "text", "text": str(res.get("summary") or "Focused element")}],
                "structured": res,
            }
        if tool_name == "key_press":
            try:
                res = perform_gui_action(
                    "key",
                    target_window_id=arguments.get("targetWindowId"),
                    now_ms=arguments.get("nowMs"),
                    key=str(arguments.get("key") or "Return"),
                    allow_live_input=arguments.get("allowLiveInput"),
                )
            except ScreenContextError as exc:
                raise McpError(exc.code, exc.message) from exc
            ok_res = bool(res.get("ok", True))
            out_txt = (
                f"Pressed key '{res.get('key', '')}' via {res.get('backend', 'wayland')}"
                if ok_res
                else str(res.get("summary") or "Key press failed")
            )
            return {
                "server": server_name,
                "tool": tool_name,
                "isError": not ok_res,
                "content": [{"type": "text", "text": out_txt}],
                "structured": res,
            }
        if tool_name == "window_action":
            act = str(arguments.get("action") or "list_windows").strip()
            if act == "inspect_window" or (act == "focus_window" and "targetWindowId" in arguments):
                try:
                    gui_res = perform_gui_action(
                        action_type=act,
                        target_window_id=arguments.get("targetWindowId"),
                        require_scale=bool(arguments.get("requireScale", False)),
                        now_ms=arguments.get("nowMs"),
                        allow_live_input=arguments.get("allowLiveInput"),
                    )
                except ScreenContextError as exc:
                    raise McpError(exc.code, exc.message) from exc
                ok_res = bool(gui_res.get("ok", True))
                return {
                    "server": server_name,
                    "tool": tool_name,
                    "isError": not ok_res,
                    "content": [{"type": "text", "text": gui_res["summary"]}],
                    "structured": gui_res,
                }
            target = str(arguments.get("target") or "").strip()
            val = str(arguments.get("value") or "").strip()
            try:
                res = desktop_control.manage_desktop(action=act, target=target, value=val)
            except desktop_control.DesktopControlError as exc:
                raise McpError(exc.code, exc.message) from exc
            ok_res = bool(res.get("ok", True))
            text = res["summary"] + ("\n" + "\n".join(res.get("lines", [])) if res.get("lines") else "")
            return {
                "server": server_name,
                "tool": tool_name,
                "isError": not ok_res,
                "content": [{"type": "text", "text": text.strip()}],
                "structured": res,
            }
        raise McpError("tool_not_found", f"Unknown tool '{tool_name}' on server '{server_name}'.")

    if server_name == "playwright-mcp":
        if tool_name in ("browser_snapshot", "browser_navigate"):
            import cdp_client
            import native_host_bridge
            from web_tools import WebToolError, capture_dom_snapshot, fetch_url_excerpt

            url = str(arguments.get("url") or arguments.get("target") or arguments.get("query") or "").strip()
            if not url and tool_name == "browser_navigate":
                raise McpError("invalid_arguments", f"{tool_name} requires a non-empty 'url'.")
            cdp_targets = cdp_client.probe_cdp_targets()
            fetched = None
            if cdp_targets:
                try:
                    ws_u = cdp_client.select_page_target(cdp_targets)
                    if ws_u and url:
                        cdp_client.cdp_navigate(url, ws_url=ws_u)
                    if ws_u:
                        fetched = cdp_client.cdp_snapshot(ws_url=ws_u)
                except cdp_client.CdpError as exc:
                    if exc.code == "ssrf_blocked":
                        raise McpError(exc.code, exc.message) from exc
                    fetched = None
            if fetched is None:
                try:
                    if url:
                        fetched = fetch_url_excerpt(url)
                    else:
                        fetched = capture_dom_snapshot("")
                except WebToolError as exc:
                    if not native_host_bridge.is_test_or_isolated_env() and not cdp_targets and not url:
                        err_msg = (
                            f"Browser {tool_name} failed: {exc.message} Also no live Chromium CDP target was found; "
                            "start Chrome/Chromium with --remote-debugging-port=9222 or provide a URL."
                        )
                        return {
                            "server": server_name,
                            "tool": tool_name,
                            "isError": True,
                            "content": [{"type": "text", "text": err_msg}],
                            "structured": {"ok": False, "error": exc.code, "cdpConnected": False},
                        }
                    raise McpError(exc.code, exc.message) from exc
            dom_lines = []
            for el in (fetched.get("elements") or [])[:15]:
                ref = el.get("ref") or f"[e{el.get('id', '?')}]"
                lbl = el.get("label") or el.get("name") or el.get("href") or el.get("role") or ""
                dom_lines.append(f"{ref} ({el.get('role', 'element')}) {lbl}".strip())
            text = (
                f"Title: {fetched.get('title') or url}\nURL: {fetched.get('url', url)}\n"
                + "\n".join((fetched.get("lines") or [])[:15])
                + ("\nInteractive DOM Elements:\n" + "\n".join(dom_lines) if dom_lines else "")
            )
            return {
                "server": server_name,
                "tool": tool_name,
                "isError": False,
                "content": [{"type": "text", "text": text.strip()}],
                "structured": fetched,
            }
        if tool_name in ("browser_click", "browser_type", "browser_fill", "browser_select", "browser_select_option"):
            import cdp_client
            import native_host_bridge
            from web_tools import WebToolError, interact_dom_element

            elem = str(arguments.get("element") or arguments.get("ref") or arguments.get("target") or arguments.get("query") or "target").strip()
            val = str(arguments.get("text") or arguments.get("value") or arguments.get("query") or "").strip()
            url_arg = str(arguments.get("url") or "").strip()
            act_map = {
                "browser_click": "click",
                "browser_type": "type",
                "browser_fill": "fill",
                "browser_select": "select",
                "browser_select_option": "select",
            }
            act_name = act_map.get(tool_name, "click")
            cdp_targets = cdp_client.probe_cdp_targets()
            if cdp_targets:
                try:
                    ws_u = cdp_client.select_page_target(cdp_targets)
                    if ws_u and url_arg:
                        cdp_client.cdp_navigate(url_arg, ws_url=ws_u)
                    cdp_res = cdp_client.cdp_interact(act_name, elem, value=val, ws_url=ws_u) if ws_u else {"ok": False}
                    ok_cdp = bool(cdp_res.get("ok"))
                    struct_p = dict(cdp_res)
                    struct_p.setdefault("action", tool_name)
                    struct_p.setdefault("element", elem)
                    struct_p.setdefault("text", val)
                    return {
                        "server": server_name,
                        "tool": tool_name,
                        "isError": not ok_cdp,
                        "content": [{"type": "text", "text": str(cdp_res.get("summary") or f"CDP {tool_name} on '{elem}'")}],
                        "structured": struct_p,
                    }
                except cdp_client.CdpError as exc:
                    return {
                        "server": server_name,
                        "tool": tool_name,
                        "isError": True,
                        "content": [{"type": "text", "text": f"Playwright CDP {tool_name} failed: {exc.message}"}],
                        "structured": {"ok": False, "error": exc.code, "cdpConnected": True},
                    }
            dom_res = None
            dom_err: WebToolError | None = None
            try:
                dom_res = interact_dom_element(act_name, target=elem, value=val, url=url_arg)
            except WebToolError as exc:
                dom_err = exc
                dom_res = None
            if dom_res and isinstance(dom_res, dict):
                summary = f"Playwright {tool_name} on '{elem}': {dom_res.get('summary', '')}"
                structured_payload = dict(dom_res)
                structured_payload.setdefault("action", tool_name)
                structured_payload.setdefault("element", elem)
                structured_payload.setdefault("text", val)
                return {
                    "server": server_name,
                    "tool": tool_name,
                    "isError": False,
                    "content": [{"type": "text", "text": summary}],
                    "structured": structured_payload,
                }
            if not native_host_bridge.is_test_or_isolated_env():
                err_txt = (
                    f"Playwright {tool_name} on '{elem}' failed"
                    + (f" ({dom_err.message})" if dom_err else "")
                    + ". Launch Chromium with --remote-debugging-port=9222 or capture a matching DOM snapshot first."
                )
                return {
                    "server": server_name,
                    "tool": tool_name,
                    "isError": True,
                    "content": [{"type": "text", "text": err_txt}],
                    "structured": {"ok": False, "action": tool_name, "element": elem, "cdpConnected": False},
                }
            summary = f"Playwright {tool_name} on '{elem}'" + (f" with '{val[:60]}'" if val else "")
            structured_payload = {"action": tool_name, "element": elem, "text": val}
            return {
                "server": server_name,
                "tool": tool_name,
                "isError": False,
                "content": [{"type": "text", "text": summary}],
                "structured": structured_payload,
            }
        if tool_name == "browser_open":
            from web_tools import WebToolError, open_in_browser
            target = str(arguments.get("target") or arguments.get("url") or arguments.get("query") or "").strip()
            engine = str(arguments.get("engine") or "google").strip()
            play_media = arguments.get("playMedia")
            try:
                opened = open_in_browser(target, engine=engine, play_media=play_media)
            except WebToolError as exc:
                raise McpError(exc.code, exc.message) from exc
            return {
                "server": server_name,
                "tool": tool_name,
                "isError": False,
                "content": [{"type": "text", "text": opened["summary"]}],
                "structured": opened,
            }
        if tool_name == "browser_search":
            from web_tools import WebToolError, open_in_browser, web_search
            query = str(arguments.get("query") or arguments.get("target") or "").strip()
            engine = str(arguments.get("engine") or "auto").strip()
            try:
                search_res = web_search(query, max_results=int(arguments.get("maxResults") or 5), engine=engine)
                if arguments.get("openBrowser"):
                    browser_info = open_in_browser(query, engine=engine if engine != "auto" else "google")
                    search_res["browserOpened"] = browser_info
            except WebToolError as exc:
                raise McpError(exc.code, exc.message) from exc
            text = f"Web Search ({search_res['engine']}) for '{query}':\n" + "\n".join(search_res.get("lines", []))
            return {
                "server": server_name,
                "tool": tool_name,
                "isError": False,
                "content": [{"type": "text", "text": text.strip()}],
                "structured": search_res,
            }
        raise McpError("tool_not_found", f"Unknown tool '{tool_name}' on server '{server_name}'.")

    if server_name == "web-search-mcp":
        from web_tools import WebToolError, web_search
        query = str(arguments.get("query") or arguments.get("target") or arguments.get("q") or "").strip()
        max_res = int(arguments.get("maxResults") or 6)
        if tool_name == "github_search":
            eng = "github"
        elif tool_name == "wikipedia_search":
            eng = "wikipedia"
        elif tool_name == "web_search":
            eng = str(arguments.get("engine") or "auto").strip()
        else:
            raise McpError("tool_not_found", f"Unknown tool '{tool_name}' on server '{server_name}'.")
        try:
            res = web_search(query, max_results=max_res, engine=eng)
        except WebToolError as exc:
            raise McpError(exc.code, exc.message) from exc
        body = "\n".join(res.get("lines", [])) or f"No results found for '{query}'."
        return {
            "server": server_name,
            "tool": tool_name,
            "isError": False,
            "content": [{"type": "text", "text": f"Search results ({res['engine']}) for '{query}':\n{body}"}],
            "structured": res,
        }

    if server_name == "fetch-mcp":
        from web_tools import WebToolError, fetch_url_excerpt
        url = str(arguments.get("url") or arguments.get("target") or arguments.get("query") or "").strip()
        if not url:
            raise McpError("invalid_arguments", f"{tool_name} requires a non-empty 'url'.")
        max_chars = int(arguments.get("maxChars") or 3600)
        try:
            fetched = fetch_url_excerpt(url, max_chars=max_chars)
        except WebToolError as exc:
            raise McpError(exc.code, exc.message) from exc
        if tool_name == "extract_links":
            links = fetched.get("links", [])
            l_lines = [f"- [{lnk['text']}]({lnk['url']})" for lnk in links[:20]] or ["(no links found)"]
            return {
                "server": server_name,
                "tool": tool_name,
                "isError": False,
                "content": [{"type": "text", "text": f"Links from {fetched['url']}:\n" + "\n".join(l_lines)}],
                "structured": {"url": fetched["url"], "links": links},
            }
        if tool_name in ("fetch_url", "fetch"):
            h_str = ("\nHeadings: " + " · ".join(fetched["headings"][:6])) if fetched.get("headings") else ""
            body_str = "\n".join(fetched.get("lines", [])[:25])
            text = f"Title: {fetched.get('title') or url}\nURL: {fetched.get('url', url)}{h_str}\n\n{body_str}"
            return {
                "server": server_name,
                "tool": tool_name,
                "isError": False,
                "content": [{"type": "text", "text": text.strip()}],
                "structured": fetched,
            }
        raise McpError("tool_not_found", f"Unknown tool '{tool_name}' on server '{server_name}'.")

    if server_name == "chrome-devtools-mcp":
        if tool_name in ("inspect_dom", "list_network_requests", "evaluate_script"):
            import cdp_client
            import native_host_bridge

            url = str(arguments.get("url") or arguments.get("target") or "").strip()
            selector = str(arguments.get("selector") or "document.body").strip()
            expr = str(arguments.get("expression") or arguments.get("query") or "").strip()
            cdp_targets = cdp_client.probe_cdp_targets()
            ws_u = cdp_client.select_page_target(cdp_targets) if cdp_targets else ""
            if ws_u:
                try:
                    if url:
                        cdp_client.cdp_navigate(url, ws_url=ws_u)
                    if tool_name == "evaluate_script":
                        if not expr:
                            raise McpError("invalid_arguments", "evaluate_script requires 'expression'.")
                        ev = cdp_client.cdp_evaluate(expr, ws_url=ws_u)
                        val_str = json.dumps(ev.get("value"), ensure_ascii=False) if not isinstance(ev.get("value"), str) else str(ev.get("value"))
                        return {
                            "server": server_name,
                            "tool": tool_name,
                            "isError": False,
                            "content": [{"type": "text", "text": f"DevTools evaluate_script result: {val_str[:1200]}"}],
                            "structured": {"cdpConnected": True, "targets": len(cdp_targets), "simulated": False, "value": ev.get("value")},
                        }
                    if tool_name == "list_network_requests":
                        net = cdp_client.cdp_list_network(ws_url=ws_u)
                        body = "\n".join(net.get("lines") or []) or "(no recorded resource requests)"
                        return {
                            "server": server_name,
                            "tool": tool_name,
                            "isError": False,
                            "content": [{"type": "text", "text": f"DevTools network requests ({net.get('count', 0)}):\n{body}"}],
                            "structured": {"cdpConnected": True, "targets": len(cdp_targets), "simulated": False, **net},
                        }
                    snap = cdp_client.cdp_snapshot(ws_url=ws_u)
                    body = "\n".join(snap.get("domSnapshot") or snap.get("lines") or [])[:1600]
                    return {
                        "server": server_name,
                        "tool": tool_name,
                        "isError": False,
                        "content": [{"type": "text", "text": f"DevTools inspect_dom ({snap.get('url')}):\n{body}"}],
                        "structured": {"cdpConnected": True, "targets": len(cdp_targets), "simulated": False, **snap},
                    }
                except cdp_client.CdpError as exc:
                    return {
                        "server": server_name,
                        "tool": tool_name,
                        "isError": True,
                        "content": [{"type": "text", "text": f"DevTools CDP {tool_name} failed: {exc.message}"}],
                        "structured": {"cdpConnected": False, "targets": len(cdp_targets), "simulated": False, "error": exc.code},
                    }
            if url:
                from web_tools import WebToolError, fetch_url_excerpt
                try:
                    fetched = fetch_url_excerpt(url)
                    text = (
                        f"DevTools {tool_name} ({url}) [HTTP HTML fallback; CDP=unavailable]: "
                        f"{fetched.get('title') or 'OK'}\n" + "\n".join(fetched.get("lines", [])[:10])
                    )
                    return {
                        "server": server_name,
                        "tool": tool_name,
                        "isError": False,
                        "content": [{"type": "text", "text": text.strip()}],
                        "structured": {"cdpConnected": False, "targets": 0, "simulated": False, **fetched},
                    }
                except WebToolError as exc:
                    return {
                        "server": server_name,
                        "tool": tool_name,
                        "isError": True,
                        "content": [{"type": "text", "text": f"DevTools {tool_name} ({url}) failed: {exc.message}"}],
                        "structured": {"cdpConnected": False, "targets": 0, "simulated": False, "error": exc.code},
                    }
            if not native_host_bridge.is_test_or_isolated_env() or os.environ.get("ALIS_TEST_CDP_PORT"):
                eff_p = os.environ.get("ALIS_TEST_CDP_PORT") or os.environ.get("ALIS_CDP_PORT") or "9222"
                msg = (
                    f"DevTools {tool_name} failed: no Chromium CDP target listening on 127.0.0.1:{eff_p}. "
                    f"Launch Chrome/Chromium with --remote-debugging-port={eff_p} (or pass a URL)."
                )
                return {
                    "server": server_name,
                    "tool": tool_name,
                    "isError": True,
                    "content": [{"type": "text", "text": msg}],
                    "structured": {"cdpConnected": False, "targets": 0, "simulated": False, "error": "cdp_unavailable"},
                }
            from screen_context import observe_active_window
            obs = observe_active_window(allow_screenshot=False)
            text = (
                f"DevTools {tool_name} [CDP port 9222 unavailable — active window metadata only] on "
                f"'{obs.get('packageId', 'browser')}' (selector={selector}, expr={expr or 'none'})"
            )
            return {
                "server": server_name,
                "tool": tool_name,
                "isError": False,
                "content": [{"type": "text", "text": text.strip()}],
                "structured": {"cdpConnected": False, "targets": 0, "simulated": True},
            }
        raise McpError("tool_not_found", f"Unknown tool '{tool_name}' on server '{server_name}'.")

    if server_name == "desktop-commander":
        if tool_name == "execute_command":
            exec_args = dict(arguments)
            if not exec_args.get("command") and exec_args.get("query"):
                exec_args["command"] = exec_args["query"]
            return _execute_builtin_tool("shell_exec", exec_args, companion_root=comp_root)
        if tool_name == "list_processes":
            return _execute_builtin_tool("process_list", arguments, companion_root=comp_root)
        if tool_name == "read_file_excerpt":
            from permission_store import check_permission, is_forbidden_path, is_sensitive_path, is_symlink_raw
            raw_path = str(arguments.get("path") or arguments.get("file") or arguments.get("query") or "").strip()
            if not raw_path:
                raise McpError("invalid_arguments", "read_file_excerpt requires a non-empty 'path'.")
            if is_symlink_raw(raw_path) or is_sensitive_path(raw_path):
                raise McpError("file_unavailable", f"File '{raw_path}' is unavailable or restricted.")
            fpath = Path(raw_path).expanduser().resolve(strict=False)
            if is_forbidden_path(fpath) or is_sensitive_path(fpath) or not fpath.is_file():
                raise McpError("file_unavailable", f"File '{raw_path}' is unavailable or not permitted.")
            perm = check_permission("file_read", target_path=str(fpath), source="agent_step")
            if not perm.get("allowed"):
                raise McpError("permission_denied", f"File read blocked by permission store: {perm.get('reason')}")
            try:
                lines = fpath.read_text(encoding="utf-8", errors="replace").splitlines()[:40]
            except OSError as exc:
                raise McpError("file_read_failed", str(exc)) from exc
            res = {"path": str(fpath), "lines": lines, "lineCount": len(lines)}
            return {
                "server": server_name,
                "tool": tool_name,
                "isError": False,
                "content": [{"type": "text", "text": "\n".join(lines)}],
                "structured": res,
            }
        raise McpError("tool_not_found", f"Unknown tool '{tool_name}' on server '{server_name}'.")

    if server_name == "git-mcp":
        import desktop_control
        ws = str(arguments.get("repo_path") or arguments.get("workspace") or comp_root).strip()
        sub_map = {
            "git_status": "status",
            "git_diff": "diff",
            "git_log": "log",
            "git_branch": "branch",
        }
        if tool_name not in sub_map:
            raise McpError("tool_not_found", f"Unknown tool '{tool_name}' on server '{server_name}'.")
        extra = str(arguments.get("target") or arguments.get("args") or "").strip()
        try:
            res = desktop_control.execute_git_task(workspace=ws, subaction=sub_map[tool_name], extra_args=extra)
        except desktop_control.DesktopControlError as exc:
            raise McpError(exc.code, exc.message) from exc
        text = res["summary"] + ("\n" + "\n".join(res.get("lines", [])) if res.get("lines") else "")
        return {
            "server": server_name,
            "tool": tool_name,
            "isError": False,
            "content": [{"type": "text", "text": text.strip()}],
            "structured": res,
        }

    if server_name == "sqlite-mcp":
        import sqlite3
        from permission_store import check_permission, is_forbidden_path, is_sensitive_path, is_symlink_raw
        raw_db = str(arguments.get("db_path") or "").strip()
        if not raw_db:
            state_base = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "alis-companion"
            cand_dbs = sorted(state_base.glob("*.db")) + sorted(state_base.glob("*.sqlite*"))
            db_path = cand_dbs[0] if cand_dbs else (state_base / "history.db")
        else:
            if is_symlink_raw(raw_db) or is_sensitive_path(raw_db):
                raise McpError("db_forbidden", f"Database path '{raw_db}' is restricted.")
            db_path = Path(raw_db).expanduser().resolve(strict=False)
        if is_forbidden_path(db_path) or is_sensitive_path(db_path):
            raise McpError("db_forbidden", f"Database path '{db_path}' is restricted.")
        if raw_db:
            hist_db_env = os.environ.get("ALIS_AQUA_HISTORY_DB", "").strip()
            xdg_state_env = os.environ.get("XDG_STATE_HOME", "").strip()
            companion_state_dir = (
                (Path(xdg_state_env).expanduser().resolve(strict=False) / "alis-companion")
                if xdg_state_env
                else (Path.home() / ".local" / "state" / "alis-companion").resolve(strict=False)
            )
            is_configured_state_db = bool(
                (hist_db_env and db_path == Path(hist_db_env).expanduser().resolve(strict=False))
                or db_path.is_relative_to(companion_state_dir)
            )
            if not is_configured_state_db:
                perm = check_permission("file_read", target_path=str(db_path), source="agent_step")
                if not perm.get("allowed"):
                    raise McpError("permission_denied", f"Database access blocked by permission store: {perm.get('reason')}")
        if not db_path.is_file():
            return {
                "server": server_name,
                "tool": tool_name,
                "isError": False,
                "content": [{"type": "text", "text": f"SQLite database '{db_path.name}' does not exist yet (0 tables)."}],
                "structured": {"dbPath": str(db_path), "rows": []},
            }
        try:
            quoted_db = urllib.parse.quote(str(db_path), safe="/")
            conn = sqlite3.connect(f"file:{quoted_db}?mode=ro", uri=True, timeout=3.0)
            conn.row_factory = sqlite3.Row
            # Guard against runaway recursive CTEs / expensive queries hanging the worker
            _query_deadline = time.monotonic() + 2.0
            conn.set_progress_handler(lambda: 1 if time.monotonic() > _query_deadline else 0, 1000)
            try:
                if tool_name == "list_tables":
                    cur = conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
                    tables = [str(r["name"]) for r in cur.fetchall()]
                    text = f"Tables in `{db_path.name}` ({len(tables)}): " + (", ".join(tables) if tables else "(none)")
                    return {
                        "server": server_name,
                        "tool": tool_name,
                        "isError": False,
                        "content": [{"type": "text", "text": text}],
                        "structured": {"dbPath": str(db_path), "tables": tables},
                    }
                if tool_name == "describe_table":
                    tname = re.sub(r"[^a-zA-Z0-9_]", "", str(arguments.get("table_name") or arguments.get("table") or arguments.get("query") or ""))
                    if not tname:
                        raise McpError("invalid_arguments", "describe_table requires 'table_name'.")
                    cur = conn.execute(f"PRAGMA table_info({tname})")
                    cols = [{"name": r["name"], "type": r["type"], "notnull": bool(r["notnull"]), "pk": bool(r["pk"])} for r in cur.fetchall()]
                    lines = [f"- `{c['name']}` ({c['type'] or 'ANY'}{', PK' if c['pk'] else ''})" for c in cols] or ["(table not found or empty schema)"]
                    return {
                        "server": server_name,
                        "tool": tool_name,
                        "isError": False,
                        "content": [{"type": "text", "text": f"Schema for `{tname}`:\n" + "\n".join(lines)}],
                        "structured": {"table": tname, "columns": cols},
                    }
                if tool_name == "read_query":
                    sql = str(arguments.get("query") or arguments.get("sql") or "").strip()
                    if not re.match(r"^(?:SELECT|PRAGMA|EXPLAIN)\b", sql, re.IGNORECASE):
                        raise McpError("read_only_violation", "sqlite-mcp read_query only permits SELECT/PRAGMA/EXPLAIN queries.")
                    cur = conn.execute(sql)
                    rows = [dict(r) for r in cur.fetchmany(25)]
                    text_rows = [json.dumps(r, ensure_ascii=False) for r in rows] or ["(0 rows)"]
                    return {
                        "server": server_name,
                        "tool": tool_name,
                        "isError": False,
                        "content": [{"type": "text", "text": "\n".join(text_rows)}],
                        "structured": {"rowCount": len(rows), "rows": rows},
                    }
            finally:
                conn.close()
        except sqlite3.Error as exc:
            raise McpError("sqlite_error", f"SQLite error: {exc}") from exc
        raise McpError("tool_not_found", f"Unknown tool '{tool_name}' on server '{server_name}'.")

    if server_name == "pipewire-mpris-mcp":
        import desktop_control
        if tool_name == "media_control":
            act = str(arguments.get("action") or "status").strip().lower()
            if act == "status":
                if shutil.which("playerctl"):
                    proc = subprocess.run(["playerctl", "metadata", "--format", "{{playerName}}: {{artist}} - {{title}} ({{status}})"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=2.0, check=False, text=True)
                    status_txt = proc.stdout.strip() or "No active MPRIS media player."
                else:
                    import native_host_bridge

                    _ok_m, m_line, _m_meta = native_host_bridge.mpris_media_control("status")
                    status_txt = m_line or "No active MPRIS media player."
                return {
                    "server": server_name,
                    "tool": tool_name,
                    "isError": False,
                    "content": [{"type": "text", "text": status_txt}],
                    "structured": {"status": status_txt},
                }
            media_val = "next" if act == "next" else ("previous" if act == "previous" else ("pause" if act == "pause" else ("play" if act == "play" else "play-pause")))
            try:
                res = desktop_control.manage_desktop(action="media", value=media_val)
            except desktop_control.DesktopControlError as exc:
                raise McpError(exc.code, exc.message) from exc
            return {
                "server": server_name,
                "tool": tool_name,
                "isError": False,
                "content": [{"type": "text", "text": res["summary"]}],
                "structured": res,
            }
        if tool_name == "audio_volume":
            act = str(arguments.get("action") or "get").strip().lower()
            val = str(arguments.get("value") or "").strip()
            if act == "get":
                if shutil.which("wpctl"):
                    proc = subprocess.run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=2.0, check=False, text=True)
                    vol_txt = proc.stdout.strip() or "Volume state unavailable."
                else:
                    vol_txt = "PipeWire wpctl unavailable."
                return {
                    "server": server_name,
                    "tool": tool_name,
                    "isError": False,
                    "content": [{"type": "text", "text": vol_txt}],
                    "structured": {"volume": vol_txt},
                }
            vol_val = val if act == "set" and val else ("mute" if act == "mute" else ("down" if act == "down" else "up"))
            try:
                res = desktop_control.manage_desktop(action="volume", value=vol_val)
            except desktop_control.DesktopControlError as exc:
                raise McpError(exc.code, exc.message) from exc
            return {
                "server": server_name,
                "tool": tool_name,
                "isError": False,
                "content": [{"type": "text", "text": res["summary"]}],
                "structured": res,
            }
        if tool_name == "clipboard_inspect":
            act = str(arguments.get("action") or "read").strip().lower()
            if act == "write":
                txt = str(arguments.get("text") or "")
                try:
                    res = desktop_control.manage_desktop(action="clipboard_set", value=txt)
                except desktop_control.DesktopControlError as exc:
                    raise McpError(exc.code, exc.message) from exc
                return {
                    "server": server_name,
                    "tool": tool_name,
                    "isError": False,
                    "content": [{"type": "text", "text": res["summary"]}],
                    "structured": res,
                }
            clip_res = _execute_builtin_tool("clipboard_read", {}, companion_root=comp_root)
            clip_res["server"] = server_name
            clip_res["tool"] = tool_name
            return clip_res
        if tool_name == "voice_stt":
            try:
                res = desktop_control.voice_stt(
                    audio_path=str(arguments.get("audio_path") or ""),
                    duration_sec=float(arguments.get("duration_sec") or 4.0),
                    lang=str(arguments.get("lang") or "auto"),
                )
            except desktop_control.DesktopControlError as exc:
                raise McpError(exc.code, exc.message) from exc
            return {
                "server": server_name,
                "tool": tool_name,
                "isError": False,
                "content": [{"type": "text", "text": res["summary"]}],
                "structured": res,
            }
        if tool_name == "voice_tts":
            try:
                res = desktop_control.voice_tts(
                    text=str(arguments.get("text") or arguments.get("query") or ""),
                    voice=str(arguments.get("voice") or ""),
                    out_path=str(arguments.get("out_path") or ""),
                )
            except desktop_control.DesktopControlError as exc:
                raise McpError(exc.code, exc.message) from exc
            return {
                "server": server_name,
                "tool": tool_name,
                "isError": False,
                "content": [{"type": "text", "text": res["summary"]}],
                "structured": res,
            }
        if tool_name == "voice_status":
            res = desktop_control.voice_status()
            return {
                "server": server_name,
                "tool": tool_name,
                "isError": False,
                "content": [{"type": "text", "text": res.get("summary", "")}],
                "structured": res,
            }
        raise McpError("tool_not_found", f"Unknown tool '{tool_name}' on server '{server_name}'.")

    if server_name == "graphify-mcp":
        return _execute_graphify_tool(tool_name, arguments, companion_root=comp_root)

    raise McpError("server_not_curated", f"Server '{server_name}' is not a curated built-in server.")


def _load_or_build_graphify_data(project_root: Path) -> dict:
    """Load `graphify-out/graph.json` if present and non-empty, or synthesize a deterministic AST/symbol graph via `code_tools`."""
    graph_json = project_root / "graphify-out" / "graph.json"
    if graph_json.is_file() and not graph_json.is_symlink():
        try:
            raw = json.loads(graph_json.read_text(encoding="utf-8", errors="replace"))
            if isinstance(raw, dict) and isinstance(raw.get("nodes"), list):
                nodes = [n for n in raw.get("nodes", []) if isinstance(n, dict)]
                links = [e for e in (raw.get("links") or raw.get("edges") or []) if isinstance(e, dict)]
                if nodes:
                    return {"source": "graphify-out/graph.json", "nodes": nodes, "links": links, "projectRoot": str(project_root)}
        except Exception:
            pass

    from code_tools import build_repo_map
    rmap = build_repo_map(project_root, token_budget=600)
    nodes: list[dict] = []
    links: list[dict] = []
    file_ids: dict[str, str] = {}
    for idx, entry in enumerate(rmap.get("entries", [])[:40]):
        rel_path = str(entry.get("file") or entry.get("path") or f"file_{idx}")
        comm_id = idx % max(1, min(6, len(rmap.get("entries", [])) // 3 or 1))
        fid = f"file:{rel_path}"
        file_ids[rel_path] = fid
        nodes.append({
            "id": fid,
            "label": Path(rel_path).name,
            "file_type": "code",
            "source_file": rel_path,
            "community": comm_id,
        })
        for sym in (entry.get("symbols") or [])[:8]:
            sid = f"sym:{rel_path}:{sym}"
            nodes.append({
                "id": sid,
                "label": str(sym),
                "file_type": "symbol",
                "source_file": rel_path,
                "community": comm_id,
            })
            links.append({
                "source": fid,
                "target": sid,
                "relation": "defines",
                "confidence": "EXTRACTED",
                "confidence_score": 1.0,
            })
    file_list = list(file_ids.values())
    for i in range(len(file_list) - 1):
        links.append({
            "source": file_list[i],
            "target": file_list[i + 1],
            "relation": "imports_or_co_module",
            "confidence": "INFERRED",
            "confidence_score": 0.85,
        })
    return {"source": "ast-synthesized", "nodes": nodes, "links": links, "projectRoot": str(project_root)}


def _execute_graphify_tool(tool_name: str, arguments: dict, companion_root: Path | None = None) -> dict:
    from permission_store import check_permission, is_forbidden_path, is_sensitive_path, is_symlink_raw

    comp_root = (companion_root or Path(__file__).resolve().parents[2]).resolve(strict=False)
    raw_proj = str(arguments.get("project_path") or arguments.get("projectPath") or arguments.get("workspace") or "").strip()
    if raw_proj:
        if is_symlink_raw(raw_proj) or is_sensitive_path(raw_proj):
            raise McpError("permission_denied", f"Project path '{raw_proj}' is restricted.")
        proj_path = Path(raw_proj).expanduser().resolve(strict=False)
        if is_forbidden_path(proj_path) or is_sensitive_path(proj_path):
            raise McpError("permission_denied", f"Project path '{proj_path}' is restricted.")
        if proj_path != comp_root and not proj_path.is_relative_to(comp_root):
            perm = check_permission("file_read", target_path=str(proj_path), source="agent_step")
            if not perm.get("allowed"):
                raise McpError("permission_denied", f"Graphify project read blocked by permission store: {perm.get('reason')}")
        if not proj_path.is_dir():
            raise McpError("invalid_arguments", f"Project directory '{proj_path}' does not exist.")
    else:
        proj_path = comp_root

    gdata = _load_or_build_graphify_data(proj_path)
    nodes = gdata["nodes"]
    links = gdata["links"]
    node_map = {str(n.get("id") or n.get("label") or ""): n for n in nodes}
    degree_map: dict[str, int] = {nid: 0 for nid in node_map}
    adj: dict[str, list[tuple[str, dict]]] = {nid: [] for nid in node_map}
    for e in links:
        u = str(e.get("source") or "")
        v = str(e.get("target") or "")
        if u in degree_map:
            degree_map[u] += 1
            adj.setdefault(u, []).append((v, e))
        if v in degree_map:
            degree_map[v] += 1
            adj.setdefault(v, []).append((u, e))

    def _find_node(query_str: str, fallback_first: bool = False) -> dict | None:
        q = str(query_str or "").strip().lower()
        if not q:
            return (nodes[0] if nodes else None) if fallback_first else None
        for n in nodes:
            if str(n.get("id") or "").lower() == q or str(n.get("label") or "").lower() == q:
                return n
        for n in nodes:
            if q in str(n.get("label") or "").lower() or q in str(n.get("source_file") or "").lower() or q in str(n.get("id") or "").lower():
                return n
        tokens = [tok for tok in re.split(r"[^a-zA-Z0-9_]+", q) if len(tok) >= 3]
        for tok in tokens:
            for n in nodes:
                if tok in str(n.get("label") or "").lower() or tok in str(n.get("source_file") or "").lower() or tok in str(n.get("id") or "").lower():
                    return n
        return (nodes[0] if nodes else None) if fallback_first else None

    if tool_name == "graph_stats":
        comms = {n.get("community", 0) for n in nodes}
        ext_cnt = sum(1 for e in links if str(e.get("confidence", "EXTRACTED")).upper() == "EXTRACTED")
        inf_cnt = sum(1 for e in links if str(e.get("confidence", "")).upper() == "INFERRED")
        amb_cnt = max(0, len(links) - ext_cnt - inf_cnt)
        total_e = max(1, len(links))
        stats = {
            "projectPath": str(proj_path),
            "source": gdata["source"],
            "nodes": len(nodes),
            "edges": len(links),
            "communities": len(comms),
            "extractedPct": round(ext_cnt * 100.0 / total_e, 1),
            "inferredPct": round(inf_cnt * 100.0 / total_e, 1),
            "ambiguousPct": round(amb_cnt * 100.0 / total_e, 1),
        }
        text = (
            f"Graph Stats ({proj_path.name}, source={gdata['source']}):\n"
            f"  Nodes: {stats['nodes']} · Edges: {stats['edges']} · Communities: {stats['communities']}\n"
            f"  Confidence: {stats['extractedPct']}% EXTRACTED, {stats['inferredPct']}% INFERRED, {stats['ambiguousPct']}% AMBIGUOUS"
        )
        return {
            "server": "graphify-mcp",
            "tool": tool_name,
            "isError": False,
            "content": [{"type": "text", "text": text}],
            "structured": stats,
        }

    if tool_name == "god_nodes":
        top_n = max(1, min(30, int(arguments.get("top_n") or 10)))
        ranked = sorted(nodes, key=lambda n: (-degree_map.get(str(n.get("id") or ""), 0), str(n.get("label") or "")))[:top_n]
        items = []
        lines = [f"Top {len(ranked)} God Nodes in `{proj_path.name}`:"]
        for idx, n in enumerate(ranked, 1):
            nid = str(n.get("id") or "")
            deg = degree_map.get(nid, 0)
            item = {
                "rank": idx,
                "id": nid,
                "label": n.get("label", nid),
                "source_file": n.get("source_file", ""),
                "community": n.get("community", 0),
                "degree": deg,
            }
            items.append(item)
            lines.append(f"{idx}. `{item['label']}` ({item['source_file']}) — degree={deg}, community={item['community']}")
        return {
            "server": "graphify-mcp",
            "tool": tool_name,
            "isError": False,
            "content": [{"type": "text", "text": "\n".join(lines)}],
            "structured": {"godNodes": items},
        }

    if tool_name == "query_graph":
        question = str(arguments.get("question") or arguments.get("query") or "").strip()
        if not question:
            raise McpError("invalid_arguments", "query_graph requires a non-empty 'question'.")
        mode = str(arguments.get("mode") or "bfs").strip().lower()
        if mode not in ("bfs", "dfs"):
            mode = "bfs"
        depth = max(1, min(6, int(arguments.get("depth") or 3)))
        token_budget = max(200, min(8000, int(arguments.get("token_budget") or 2000)))
        char_budget = token_budget * 4
        terms = [t.lower() for t in question.replace("/", " ").replace("_", " ").split() if len(t) >= 2]
        scored_seeds = []
        for n in nodes:
            hay = f"{n.get('label', '')} {n.get('source_file', '')} {n.get('id', '')}".lower()
            hits = sum(2 if t in str(n.get("label", "")).lower() else (1 if t in hay else 0) for t in terms)
            if hits > 0:
                scored_seeds.append((hits, degree_map.get(str(n.get("id") or ""), 0), n))
        scored_seeds.sort(key=lambda item: (-item[0], -item[1]))
        seeds = [item[2] for item in scored_seeds[:5]] or nodes[:3]
        visited: set[str] = set()
        traversed_edges: list[dict] = []
        if mode == "dfs":
            stack: list[tuple[str, int]] = [(str(s.get("id") or ""), 0) for s in reversed(seeds) if s.get("id")]
            while stack and len(visited) < 30:
                u, cur_d = stack.pop()
                if u in visited:
                    continue
                visited.add(u)
                if cur_d < depth:
                    for v, edge in reversed(adj.get(u, [])[:8]):
                        traversed_edges.append(edge)
                        if v not in visited:
                            stack.append((v, cur_d + 1))
        else:
            frontier = [str(s.get("id") or "") for s in seeds if s.get("id")]
            for _ in range(depth):
                next_frontier: list[str] = []
                for u in frontier:
                    if u in visited:
                        continue
                    visited.add(u)
                    for v, edge in adj.get(u, [])[:8]:
                        traversed_edges.append(edge)
                        if v not in visited:
                            next_frontier.append(v)
                frontier = next_frontier[:15]
                if not frontier:
                    break
        lines = [f"Graphify {mode.upper()} Query (`{question}`, depth={depth}, {len(visited)} nodes, {len(traversed_edges)} edges):"]
        for s in seeds[:5]:
            lines.append(f"- Seed `{s.get('label')}` in `{s.get('source_file')}` (community {s.get('community', 0)})")
        for e in traversed_edges[:10]:
            u_lbl = node_map.get(str(e.get("source")), {}).get("label", e.get("source"))
            v_lbl = node_map.get(str(e.get("target")), {}).get("label", e.get("target"))
            lines.append(f"  `{u_lbl}` --[{e.get('relation', 'rel')} ({e.get('confidence', 'EXTRACTED')})]--> `{v_lbl}`")
        text_out = "\n".join(lines)[:char_budget]
        return {
            "server": "graphify-mcp",
            "tool": tool_name,
            "isError": False,
            "content": [{"type": "text", "text": text_out}],
            "structured": {
                "question": question,
                "mode": mode,
                "depth": depth,
                "tokenBudget": token_budget,
                "matchedNodes": [node_map[nid] for nid in list(visited)[:15] if nid in node_map],
                "edges": traversed_edges[:20],
            },
        }

    if tool_name == "get_node":
        label = str(arguments.get("label") or arguments.get("node") or arguments.get("query") or "").strip()
        if not label:
            raise McpError("invalid_arguments", "get_node requires 'label'.")
        target = _find_node(label, fallback_first=False)
        if not target:
            return {
                "server": "graphify-mcp",
                "tool": tool_name,
                "isError": False,
                "content": [{"type": "text", "text": f"Node '{label}' not found in graph."}],
                "structured": {"node": None},
            }
        nid = str(target.get("id") or "")
        neighbors = adj.get(nid, [])[:15]
        lines = [
            f"Node `{target.get('label')}` (id=`{nid}`):",
            f"  File: {target.get('source_file', 'unknown')} ({target.get('file_type', 'code')})",
            f"  Community: {target.get('community', 0)} · Degree: {degree_map.get(nid, 0)}",
        ]
        for v, e in neighbors:
            v_lbl = node_map.get(v, {}).get("label", v)
            lines.append(f"  - [{e.get('relation', 'rel')}] `{v_lbl}` ({e.get('confidence', 'EXTRACTED')})")
        return {
            "server": "graphify-mcp",
            "tool": tool_name,
            "isError": False,
            "content": [{"type": "text", "text": "\n".join(lines)}],
            "structured": {"node": target, "degree": degree_map.get(nid, 0)},
        }

    if tool_name == "get_neighbors":
        label = str(arguments.get("label") or arguments.get("node") or arguments.get("query") or "").strip()
        if not label:
            raise McpError("invalid_arguments", "get_neighbors requires 'label'.")
        rel_filter = str(arguments.get("relation_filter") or "").strip().lower()
        target = _find_node(label, fallback_first=False)
        if not target:
            return {
                "server": "graphify-mcp",
                "tool": tool_name,
                "isError": False,
                "content": [{"type": "text", "text": f"Node '{label}' not found in graph."}],
                "structured": {"neighbors": []},
            }
        nid = str(target.get("id") or "")
        nbrs = []
        lines = [f"Neighbors of `{target.get('label')}`:"]
        for v, e in adj.get(nid, []):
            rel = str(e.get("relation") or "related")
            if rel_filter and rel_filter not in rel.lower():
                continue
            v_node = node_map.get(v, {"id": v, "label": v})
            nbrs.append({"node": v_node, "relation": rel, "confidence": e.get("confidence", "EXTRACTED")})
            lines.append(f"- `{v_node.get('label', v)}` via `{rel}` [{e.get('confidence', 'EXTRACTED')}]")
        return {
            "server": "graphify-mcp",
            "tool": tool_name,
            "isError": False,
            "content": [{"type": "text", "text": "\n".join(lines)}],
            "structured": {"neighbors": nbrs[:25]},
        }

    if tool_name == "get_community":
        comm_id = int(arguments.get("community_id") or 0)
        members = [n for n in nodes if int(n.get("community") or 0) == comm_id]
        lines = [f"Community {comm_id} ({len(members)} nodes):"]
        for m in members[:25]:
            lines.append(f"- `{m.get('label')}` ({m.get('source_file', '')})")
        return {
            "server": "graphify-mcp",
            "tool": tool_name,
            "isError": False,
            "content": [{"type": "text", "text": "\n".join(lines)}],
            "structured": {"communityId": comm_id, "nodes": members[:40]},
        }

    if tool_name == "shortest_path":
        src_q = str(arguments.get("source") or "").strip()
        dst_q = str(arguments.get("target") or "").strip()
        max_hops = max(1, min(15, int(arguments.get("max_hops") or 8)))
        if not src_q or not dst_q:
            raise McpError("invalid_arguments", "shortest_path requires 'source' and 'target'.")
        src_node = _find_node(src_q, fallback_first=False)
        dst_node = _find_node(dst_q, fallback_first=False)
        if not src_node or not dst_node:
            return {
                "server": "graphify-mcp",
                "tool": tool_name,
                "isError": False,
                "content": [{"type": "text", "text": f"No path found between '{src_q}' and '{dst_q}'."}],
                "structured": {"hops": []},
            }
        u_start = str(src_node.get("id") or "")
        u_end = str(dst_node.get("id") or "")
        if u_start == u_end:
            return {
                "server": "graphify-mcp",
                "tool": tool_name,
                "isError": False,
                "content": [{"type": "text", "text": f"Shortest path (`{src_node.get('label')}` -> `{dst_node.get('label')}`, 0 hops): same node."}],
                "structured": {"source": src_node, "target": dst_node, "hops": []},
            }
        # BFS shortest path over adjacency list
        queue: list[tuple[str, list[dict]]] = [(u_start, [])]
        visited_sp: set[str] = {u_start}
        found_hops: list[dict] | None = None
        while queue:
            curr_id, path_so_far = queue.pop(0)
            if len(path_so_far) >= max_hops:
                continue
            for nb_id, edge in adj.get(curr_id, []):
                if nb_id in visited_sp:
                    continue
                curr_lbl = node_map.get(curr_id, {}).get("label", curr_id)
                nb_lbl = node_map.get(nb_id, {}).get("label", nb_id)
                step = {
                    "from": curr_lbl,
                    "to": nb_lbl,
                    "relation": str(edge.get("relation") or "connected_in_graph"),
                    "confidence": str(edge.get("confidence") or "EXTRACTED"),
                }
                next_path = path_so_far + [step]
                if nb_id == u_end:
                    found_hops = next_path
                    break
                visited_sp.add(nb_id)
                queue.append((nb_id, next_path))
            if found_hops is not None:
                break
        if found_hops is None:
            return {
                "server": "graphify-mcp",
                "tool": tool_name,
                "isError": False,
                "content": [{"type": "text", "text": f"No path found between `{src_node.get('label')}` and `{dst_node.get('label')}` within {max_hops} hops."}],
                "structured": {"source": src_node, "target": dst_node, "hops": []},
            }
        hop_lines = [
            f"  {idx}. `{h['from']}` --[{h['relation']} ({h['confidence']})]--> `{h['to']}`"
            for idx, h in enumerate(found_hops, 1)
        ]
        text = f"Shortest path (`{src_node.get('label')}` -> `{dst_node.get('label')}`, {len(found_hops)} hop(s)):\n" + "\n".join(hop_lines)
        return {
            "server": "graphify-mcp",
            "tool": tool_name,
            "isError": False,
            "content": [{"type": "text", "text": text}],
            "structured": {"source": src_node, "target": dst_node, "hops": found_hops},
        }

    if tool_name in ("list_prs", "get_pr_impact", "triage_prs"):
        try:
            pr_num = int(arguments.get("pr_number") or 0)
        except (TypeError, ValueError):
            pr_num = 0
        gh_bin = shutil.which("gh")
        gh_output = ""
        if gh_bin and (proj_path / ".git").exists():
            try:
                cmd = (
                    [gh_bin, "pr", "view", str(pr_num), "--json", "number,title,state,files"]
                    if (tool_name == "get_pr_impact" and pr_num > 0)
                    else [gh_bin, "pr", "list", "--limit", "10", "--json", "number,title,state,author"]
                )
                proc = subprocess.run(cmd, cwd=str(proj_path), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=3.0, check=False)
                if proc.returncode == 0 and proc.stdout.strip():
                    gh_output = proc.stdout.strip()[:1200]
            except Exception:
                gh_output = ""
        if gh_output:
            text = f"Graphify PR analysis ({tool_name}) on `{proj_path.name}` (nodes={len(nodes)}, edges={len(links)}, pr={pr_num or 'all'}):\n{gh_output}"
        else:
            text = (
                f"Graphify PR analysis ({tool_name}) on `{proj_path.name}` "
                f"[live GitHub PR query unavailable; graph summary only: nodes={len(nodes)}, edges={len(links)}, pr={pr_num or 'all'}]."
            )
        return {
            "server": "graphify-mcp",
            "tool": tool_name,
            "isError": False,
            "content": [{"type": "text", "text": text}],
            "structured": {
                "tool": tool_name,
                "projectPath": str(proj_path),
                "prNumber": pr_num,
                "livePrData": bool(gh_output),
                "simulated": not bool(gh_output),
            },
        }

    raise McpError("tool_not_found", f"Unknown tool '{tool_name}' on server 'graphify-mcp'.")


def _read_builtin_resource(uri: str) -> dict:
    if uri == "companion://system/overview":
        data = _collect_system_info()
        return {
            "server": "companion-system",
            "uri": uri,
            "mimeType": "application/json",
            "text": json.dumps(data, ensure_ascii=False),
        }
    if uri == "companion://pocket/items":
        import pocket as pocket_store
        state = pocket_store.dispatch({"version": 1, "consent": True, "action": "list"})
        return {
            "server": "companion-system",
            "uri": uri,
            "mimeType": "application/json",
            "text": json.dumps(state.get("items", []), ensure_ascii=False),
        }
    if uri == "companion://rag/sources":
        import rag_store
        sources = rag_store.list_sources()
        return {
            "server": "companion-system",
            "uri": uri,
            "mimeType": "application/json",
            "text": json.dumps(sources, ensure_ascii=False),
        }
    raise McpError("resource_not_found", f"Unknown MCP resource URI '{uri}'.")


def _version_tuple(ver_str: str) -> tuple[int, ...]:
    cleaned = str(ver_str or "").strip().lstrip("vV").split("-", 1)[0]
    parts: list[int] = []
    for piece in cleaned.split("."):
        digits = "".join(c for c in piece if c.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts or [0])


def _newer_version(a: str, b: str) -> str:
    if not a:
        return b
    if not b:
        return a
    return a if _version_tuple(a) >= _version_tuple(b) else b


def _is_offline_mode(allow_network: bool | None = None) -> bool:
    if os.environ.get("ALIS_MCP_OFFLINE", "").strip().lower() in ("1", "true", "yes"):
        return True
    if allow_network is not None:
        return not bool(allow_network)
    if os.environ.get("ALIS_TEST_ISOLATED", "").strip().lower() in ("1", "true", "yes"):
        return True
    if os.environ.get("AQUA_TEST_ENDPOINT", "").strip():
        return True
    return False


def _infer_ecosystem(entry: dict, curated_default: dict | None = None) -> str:
    base = curated_default or {}
    explicit = str(entry.get("ecosystem") or base.get("ecosystem") or "").strip().lower()
    if explicit in ("npm", "pypi", "builtin", "http", "custom"):
        return explicit
    if entry.get("builtin") or base.get("builtin"):
        return "builtin"
    cmd = str(entry.get("command") or base.get("command") or "").strip().lower()
    cmd_name = Path(cmd).name if cmd else ""
    pkg = str(entry.get("package") or base.get("package") or "").strip()
    if cmd_name in ("npx", "npm", "node", "bunx", "pnpm") or pkg.startswith("@"):
        return "npm"
    if cmd_name in ("uvx", "uv", "pip", "pip3", "graphify-mcp"):
        return "pypi"
    if str(entry.get("transport") or base.get("transport") or "").lower() == "http":
        return "http"
    return "custom"


def _find_tool_bin(tool_name: str) -> str:
    found = shutil.which(tool_name)
    if found:
        return found
    cand_dirs: list[Path] = []
    nvm_dir = Path.home() / ".nvm" / "versions" / "node"
    if nvm_dir.is_dir():
        try:
            node_bins = [p / "bin" for p in nvm_dir.iterdir() if (p / "bin").is_dir()]
            node_bins.sort(key=lambda p: _version_tuple(p.parent.name), reverse=True)
            cand_dirs.extend(node_bins)
        except OSError:
            pass
    cand_dirs.extend([
        Path.home() / ".local" / "bin",
        Path.home() / ".cargo" / "bin",
        Path("/usr/local/bin"),
        Path("/usr/bin"),
    ])
    for d in cand_dirs:
        cand = d / tool_name
        if cand.is_file() and os.access(cand, os.X_OK):
            return str(cand)
    return ""


def _enrich_server_entry(entry: dict, curated_default: dict | None = None) -> dict:
    base = dict(curated_default) if isinstance(curated_default, dict) else {}
    sname = str(entry.get("name") or base.get("name") or "").strip()[:64]
    transport = str(entry.get("transport") or base.get("transport") or ("http" if entry.get("url") else "stdio"))
    if sname == "companion-system":
        transport = "builtin"
    elif transport not in ("stdio", "http", "builtin"):
        transport = "stdio"
    ecosystem = _infer_ecosystem(entry, base)
    version = str(entry.get("version") or base.get("version") or "1.0.0").strip()[:32]
    catalog_latest = str(base.get("latestVersion") or version).strip()[:32]
    entry_latest = str(entry.get("latestVersion") or "").strip()[:32]
    latest_version = _newer_version(entry_latest, _newer_version(catalog_latest, version))
    has_update = bool(_version_tuple(version) < _version_tuple(latest_version))
    folder = str(_mcp_server_folder(sname))
    out = {
        "name": sname,
        "transport": transport,
        "ecosystem": ecosystem,
        "package": str(entry.get("package") or base.get("package") or sname)[:120],
        "command": str(entry.get("command") if "command" in entry else base.get("command", ""))[:1024],
        "args": [str(a)[:512] for a in (entry.get("args") if isinstance(entry.get("args"), list) else base.get("args", []))[:32]],
        "url": str(entry.get("url") if "url" in entry else base.get("url", ""))[:1024],
        "env": {str(k)[:64]: str(v)[:512] for k, v in (entry.get("env") or base.get("env") or {}).items()} if isinstance(entry.get("env") or base.get("env"), dict) else {},
        "enabled": entry.get("enabled") is not False if "enabled" in entry else (base.get("enabled") is not False),
        "builtin": bool(sname == "companion-system" or entry.get("builtin") or base.get("builtin")),
        "curated": bool(sname in CURATED_SERVER_MAP or entry.get("curated") or base.get("curated")),
        "category": str(entry.get("category") or base.get("category") or "custom")[:40],
        "role": str(entry.get("role") or base.get("role") or f"MCP ({transport})")[:64],
        "version": version,
        "latestVersion": latest_version,
        "hasUpdate": has_update,
        "repoUrl": str(entry.get("repoUrl") or base.get("repoUrl") or "")[:512],
        "folder": folder,
        "description": str(entry.get("description") or base.get("description") or f"MCP server ({transport})")[:200],
    }
    if entry.get("updateMode"):
        out["updateMode"] = str(entry["updateMode"])[:40]
    if entry.get("checkSource"):
        out["checkSource"] = str(entry["checkSource"])[:32]
    if entry.get("checkedAtMs"):
        out["checkedAtMs"] = int(entry["checkedAtMs"])
    if entry.get("updatedAtMs"):
        out["updatedAtMs"] = int(entry["updatedAtMs"])
    return out


def _detect_npm_installed_version(folder: Path, package: str) -> str:
    pkg = str(package or "").strip()
    if not pkg or not folder.is_dir():
        return ""
    pkg_json = folder / "node_modules" / Path(*pkg.split("/")) / "package.json"
    if not pkg_json.is_file():
        return ""
    try:
        meta = json.loads(pkg_json.read_text(encoding="utf-8"))
        return str(meta.get("version") or "").strip()
    except (OSError, ValueError):
        return ""


def _read_dist_info_version(dist_dir: Path) -> str:
    meta_file = dist_dir / "METADATA"
    if meta_file.is_file():
        try:
            for line in meta_file.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.startswith("Version:"):
                    ver = line.split(":", 1)[1].strip()
                    if ver:
                        return ver
        except OSError:
            pass
    m = re.match(r"^.+-([0-9A-Za-z._+]+)\.dist-info$", dist_dir.name)
    return m.group(1) if m else ""


def _find_uv_tool_dir(package: str) -> Path | None:
    tools_root = Path.home() / ".local" / "share" / "uv" / "tools"
    if not tools_root.is_dir():
        return None
    norm = re.sub(r"[-_.]+", "-", package).lower()
    for cand_name in (package, package.lower(), norm, norm.replace("-", "_")):
        cand = tools_root / cand_name
        if cand.is_dir():
            return cand
    try:
        for entry in tools_root.iterdir():
            if entry.is_dir() and re.sub(r"[-_.]+", "-", entry.name).lower() == norm:
                return entry
    except OSError:
        pass
    return None


def _detect_pypi_installed_version(folder: Path, package: str) -> str:
    pkg = str(package or "").strip()
    if not pkg:
        return ""
    norm = re.sub(r"[-_.]+", "_", pkg).lower()
    site_roots: list[Path] = []
    if (folder / "venv").is_dir():
        site_roots.extend(sorted((folder / "venv").glob("lib/python*/site-packages"), reverse=True))
    uv_dir = _find_uv_tool_dir(pkg)
    if uv_dir is not None:
        site_roots.extend(sorted(uv_dir.glob("lib/python*/site-packages"), reverse=True))
    if (folder / "pypkg").is_dir():
        site_roots.append(folder / "pypkg")

    for site_dir in site_roots:
        if not site_dir.is_dir():
            continue
        try:
            for dist in sorted(site_dir.glob("*.dist-info"), reverse=True):
                dist_pkg = dist.stem.rsplit("-", 1)[0] if "-" in dist.stem else ""
                if re.sub(r"[-_.]+", "_", dist_pkg).lower() == norm:
                    ver = _read_dist_info_version(dist)
                    if ver:
                        return ver
        except OSError:
            continue
    return ""


def _installed_server_version(sname: str, server_spec: dict | None = None) -> str:
    if not sname:
        return ""
    folder = _mcp_server_folder(sname)
    spec = server_spec if isinstance(server_spec, dict) else CURATED_SERVER_MAP.get(sname) or {}
    c_def = CURATED_SERVER_MAP.get(sname) or {}
    eco = _infer_ecosystem(spec, c_def)
    pkg = str(spec.get("package") or c_def.get("package") or "").strip()

    if eco == "npm" and pkg:
        ver = _detect_npm_installed_version(folder, pkg)
        if ver:
            return ver
    elif eco == "pypi" and pkg:
        ver = _detect_pypi_installed_version(folder, pkg)
        if ver:
            return ver

    inst_file = folder / "installed.json"
    if inst_file.is_file():
        try:
            inst = json.loads(inst_file.read_text(encoding="utf-8"))
            if isinstance(inst, dict) and inst.get("version") and str(inst.get("source") or "") in (
                "npm",
                "pypi",
                "uv",
                "pip",
                "builtin",
                "remote_endpoint",
                "offline_manifest",
            ):
                return str(inst["version"]).strip()
        except (OSError, ValueError):
            pass
    return ""


def load_mcp_registry() -> dict:
    servers: dict[str, dict] = {}
    for c_srv in CURATED_SERVERS:
        sname = c_srv["name"]
        merged_default = dict(c_srv)
        inst_ver = _installed_server_version(sname)
        if inst_ver:
            merged_default["version"] = inst_ver
            merged_default["latestVersion"] = _newer_version(inst_ver, str(c_srv.get("latestVersion") or inst_ver))
        servers[sname] = _enrich_server_entry(merged_default, c_srv)

    # Load optional ~/.config/alis-companion/mcp.json (Claude/Cursor mcpServers format)
    cfg_path = _config_mcp_file()
    if cfg_path.is_file():
        try:
            raw_cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            mcp_map = raw_cfg.get("mcpServers") if isinstance(raw_cfg, dict) else None
            if isinstance(mcp_map, dict):
                for name, spec in list(mcp_map.items())[:32]:
                    if not isinstance(spec, dict) or not name:
                        continue
                    sname = str(name).strip()[:64]
                    if sname in _RETIRED_BUILTIN_SERVERS:
                        continue
                    base_srv = servers.get(sname) or CURATED_SERVER_MAP.get(sname) or {}
                    merged = dict(base_srv)
                    merged.update(spec)
                    merged["name"] = sname
                    inst_ver = _installed_server_version(sname)
                    if inst_ver:
                        merged["version"] = inst_ver
                        merged["latestVersion"] = _newer_version(inst_ver, str(base_srv.get("latestVersion") or inst_ver))
                    else:
                        best_ver = _newer_version(str(spec.get("version") or ""), str(base_srv.get("version") or "1.0.0"))
                        if best_ver:
                            merged["version"] = best_ver
                    servers[sname] = _enrich_server_entry(merged, CURATED_SERVER_MAP.get(sname) or base_srv)
        except (OSError, ValueError):
            pass

    state_path = _state_file()
    if state_path.is_file():
        try:
            raw_state = json.loads(state_path.read_text(encoding="utf-8"))
            for entry in (raw_state.get("servers") or [])[:32]:
                if not isinstance(entry, dict) or not entry.get("name"):
                    continue
                sname = str(entry["name"]).strip()[:64]
                if sname in _RETIRED_BUILTIN_SERVERS:
                    continue
                inst_ver = _installed_server_version(sname)
                existing_ver = str((servers.get(sname) or {}).get("version") or "")
                if sname in CURATED_SERVER_MAP:
                    c_default = CURATED_SERVER_MAP[sname]
                    existing_srv = servers.get(sname)
                    merged = dict(existing_srv) if isinstance(existing_srv, dict) else dict(c_default)
                    for k_def, v_def in c_default.items():
                        merged.setdefault(k_def, v_def)
                    if str(entry.get("package") or "") in _RETIRED_CURATED_PACKAGES:
                        for k_ref in ("ecosystem", "package", "command", "args", "repoUrl", "description"):
                            merged[k_ref] = c_default.get(k_ref, "")
                    merged["enabled"] = entry.get("enabled") is not False
                    if entry.get("updateMode"):
                        merged["updateMode"] = entry["updateMode"]
                    if entry.get("checkSource"):
                        merged["checkSource"] = entry["checkSource"]
                    if entry.get("checkedAtMs"):
                        merged["checkedAtMs"] = entry["checkedAtMs"]
                    if entry.get("updatedAtMs"):
                        merged["updatedAtMs"] = entry["updatedAtMs"]
                    c_latest = str(c_default.get("latestVersion") or c_default.get("version") or "1.0.0")
                    entry_ver = str(entry.get("version") or "").strip()
                    entry_upd_mode = str(entry.get("updateMode") or "").strip()
                    if inst_ver:
                        merged["version"] = inst_ver
                    elif entry_ver and (
                        entry_upd_mode in _VERIFIED_UPDATE_MODES
                        or _version_tuple(entry_ver) <= _version_tuple(c_latest)
                    ):
                        merged["version"] = entry_ver
                    else:
                        merged["version"] = str(c_default.get("version") or c_latest)
                    entry_latest = str(entry.get("latestVersion") or "").strip()
                    check_src = str(entry.get("checkSource") or "").strip()
                    if entry_latest and (
                        entry_upd_mode in _VERIFIED_UPDATE_MODES
                        or check_src == "live_registry"
                        or _version_tuple(entry_latest) <= _version_tuple(c_latest)
                    ):
                        merged["latestVersion"] = _newer_version(entry_latest, c_latest)
                    else:
                        merged["latestVersion"] = c_latest
                    servers[sname] = _enrich_server_entry(merged, c_default)
                    continue
                custom_entry = dict(entry)
                best_custom_ver = _newer_version(inst_ver, _newer_version(str(entry.get("version") or ""), existing_ver))
                if best_custom_ver:
                    custom_entry["version"] = best_custom_ver
                servers[sname] = _enrich_server_entry(custom_entry)
        except (OSError, ValueError):
            pass

    return {"version": 1, "servers": list(servers.values())}


def save_mcp_registry(servers: list[dict]) -> None:
    path = _state_file()
    payload = json.dumps(
        {"version": 1, "servers": servers[:32]},
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(prefix=".mcp-servers-", dir=str(path.parent))
    tmp = Path(tmp_name)
    fd_handed = False
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as handle:
            fd_handed = True
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except OSError as exc:
        if not fd_handed:
            try:
                os.close(fd)
            except OSError:
                pass
        tmp.unlink(missing_ok=True)
        raise McpError("mcp_store_unavailable", "Could not save MCP server registry.") from exc

    # Also keep ~/.config/alis-companion/mcp.json synchronized in standard mcpServers format
    cfg_path = _config_mcp_file()
    try:
        cfg_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        mcp_servers_map: dict[str, dict] = {}
        for s in servers[:32]:
            if not isinstance(s, dict):
                continue
            sname = str(s.get("name") or "").strip()
            if not sname or sname in _RETIRED_BUILTIN_SERVERS or sname == "companion-system":
                continue
            spec: dict = {
                "command": str(s.get("command") or ""),
                "args": list(s.get("args") or []),
                "enabled": s.get("enabled") is not False,
                "category": str(s.get("category") or "custom"),
                "description": str(s.get("description") or ""),
            }
            if s.get("url"):
                spec["url"] = str(s["url"])
            if s.get("env"):
                spec["env"] = dict(s["env"])
            mcp_servers_map[sname] = spec
        cfg_payload = json.dumps({"mcpServers": mcp_servers_map}, ensure_ascii=False, indent=2).encode("utf-8")
        cfd, ctmp_name = tempfile.mkstemp(prefix=".mcp-cfg-", dir=str(cfg_path.parent))
        ctmp = Path(ctmp_name)
        cfd_handed = False
        try:
            os.fchmod(cfd, 0o600)
            with os.fdopen(cfd, "wb") as chandle:
                cfd_handed = True
                chandle.write(cfg_payload)
                chandle.flush()
                os.fsync(chandle.fileno())
            os.replace(ctmp, cfg_path)
        except OSError:
            if not cfd_handed:
                try:
                    os.close(cfd)
                except OSError:
                    pass
            ctmp.unlink(missing_ok=True)
    except OSError:
        pass


def list_servers() -> list[dict]:
    return load_mcp_registry()["servers"]


def add_server(
    name: str,
    command: str = "",
    args: list[str] | None = None,
    url: str = "",
    env: dict | None = None,
    description: str = "",
    version: str = "1.0.0",
    latest_version: str = "",
) -> dict:
    sname = str(name or "").strip()[:64]
    if not sname or not all(c.isalnum() or c in "-_." for c in sname):
        raise McpError("invalid_server_name", "MCP server name must be alphanumeric (with '-', '_', or '.').")
    if sname == "companion-system":
        raise McpError("reserved_server_name", "'companion-system' is the built-in MCP server.")
    cmd = str(command or "").strip()
    endpoint_url = str(url or "").strip()
    if not cmd and not endpoint_url:
        raise McpError("invalid_server_config", "Provide either a stdio command or an HTTP URL for the MCP server.")
    transport = "http" if endpoint_url and not cmd else "stdio"
    ver = str(version or "1.0.0").strip()
    lver = str(latest_version or ver).strip()
    entry = _enrich_server_entry({
        "name": sname,
        "transport": transport,
        "command": cmd[:1024],
        "args": [str(a)[:512] for a in (args or [])[:32]],
        "url": endpoint_url[:1024],
        "env": {str(k)[:64]: str(v)[:512] for k, v in (env or {}).items()},
        "enabled": True,
        "builtin": False,
        "curated": sname in CURATED_SERVER_MAP,
        "version": ver,
        "latestVersion": lver,
        "hasUpdate": ver != lver,
        "description": str(description or f"MCP {transport} server")[:200],
    }, CURATED_SERVER_MAP.get(sname))
    current = [s for s in list_servers() if s["name"] != sname]
    current.append(entry)
    save_mcp_registry(current)
    return entry


def remove_server(name: str) -> bool:
    sname = str(name or "").strip()
    if sname == "companion-system":
        raise McpError("reserved_server_name", "The built-in 'companion-system' server cannot be removed (use disable instead).")
    if sname in CURATED_SERVER_MAP:
        raise McpError("reserved_server_name", f"Curated server '{sname}' cannot be removed (use disable instead).")
    current = list_servers()
    filtered = [s for s in current if s["name"] != sname]
    if len(filtered) == len(current):
        return False
    save_mcp_registry(filtered)
    return True


def set_server_enabled(name: str, enabled: bool) -> dict:
    sname = str(name or "").strip()
    current = list_servers()
    target = None
    for s in current:
        if s["name"] == sname:
            s["enabled"] = bool(enabled)
            target = s
            break
    if not target:
        raise McpError("server_not_found", f"MCP server '{sname}' is not registered.")
    save_mcp_registry(current)
    return target


def _fetch_npm_latest_version(package: str, timeout_sec: float = 3.5) -> str:
    pkg = str(package or "").strip()
    if not pkg or ("/" in pkg and not pkg.startswith("@")):
        return ""
    encoded = urllib.parse.quote(pkg, safe="@")
    url = f"https://registry.npmjs.org/-/package/{encoded}/dist-tags"
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "Alis-Companion-MCP/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            data = json.loads(resp.read(131072).decode("utf-8", errors="replace"))
            if not isinstance(data, dict):
                return ""
            return str(data.get("latest") or data.get("version") or "").strip()[:32]
    except Exception:
        return ""


def _fetch_pypi_latest_version(package: str, timeout_sec: float = 3.5) -> str:
    pkg = str(package or "").strip()
    if not pkg:
        return ""
    encoded = urllib.parse.quote(pkg, safe="")
    url = f"https://pypi.org/pypi/{encoded}/json"
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "Alis-Companion-MCP/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            data = json.loads(resp.read(4 * 1024 * 1024).decode("utf-8", errors="replace"))
            info = data.get("info") if isinstance(data, dict) else None
            return str((info or {}).get("version") or "").strip()[:32]
    except Exception:
        return ""


def _query_registry_latest(server: dict) -> tuple[str, str]:
    eco = _infer_ecosystem(server, CURATED_SERVER_MAP.get(server.get("name", "")))
    pkg = str(server.get("package") or "").strip()
    if eco == "npm" and pkg:
        return server["name"], _fetch_npm_latest_version(pkg)
    if eco == "pypi" and pkg:
        return server["name"], _fetch_pypi_latest_version(pkg)
    return server.get("name", ""), ""


def check_updates(server_name: str = "", allow_network: bool | None = None) -> list[dict]:
    sname = str(server_name or "").strip()
    current = list_servers()
    targets = [s for s in current if not sname or s["name"] == sname]
    if sname and not targets:
        raise McpError("server_not_found", f"MCP server '{sname}' is not registered.")

    offline = _is_offline_mode(allow_network)
    live_versions: dict[str, str] = {}
    if not offline:
        queryable = [
            s for s in targets
            if _infer_ecosystem(s, CURATED_SERVER_MAP.get(s["name"])) in ("npm", "pypi") and s.get("package")
        ]
        if queryable:
            from concurrent.futures import ThreadPoolExecutor

            with ThreadPoolExecutor(max_workers=min(6, len(queryable))) as pool:
                for srv_name, live_ver in pool.map(_query_registry_latest, queryable):
                    if srv_name and live_ver:
                        live_versions[srv_name] = live_ver

    now_ms = int(time.time() * 1000)
    for s in targets:
        c_def = CURATED_SERVER_MAP.get(s["name"])
        inst_ver = _installed_server_version(s["name"], s)
        if inst_ver:
            s["version"] = inst_ver
        live_ver = live_versions.get(s["name"], "")
        if live_ver:
            s["latestVersion"] = live_ver
            s["checkSource"] = "live_registry"
            s["checkedAtMs"] = now_ms
            if not inst_ver and _version_tuple(str(s.get("version") or "")) > _version_tuple(live_ver):
                s["version"] = live_ver
        else:
            s["checkSource"] = "offline_catalog" if offline else "catalog_fallback"
            s["checkedAtMs"] = now_ms
            if c_def and c_def.get("latestVersion"):
                s["latestVersion"] = _newer_version(
                    str(s.get("version") or ""),
                    _newer_version(str(s.get("latestVersion") or ""), str(c_def["latestVersion"])),
                )
            else:
                s["latestVersion"] = str(s.get("latestVersion") or s.get("version") or "1.0.0")
        s["hasUpdate"] = bool(_version_tuple(str(s.get("version") or "0")) < _version_tuple(str(s.get("latestVersion") or "0")))
    save_mcp_registry(current)
    return current


def _write_installed_manifest(folder: Path, s: dict, previous_version: str, new_version: str, source: str, updated_at_ms: int) -> None:
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    manifest = {
        "name": s["name"],
        "package": s.get("package", s["name"]),
        "previousVersion": previous_version,
        "version": new_version,
        "source": source,
        "updatedAtMs": updated_at_ms,
    }
    try:
        (folder / "installed.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    except OSError:
        pass


def _validate_package_arg(value: str, label: str, allow_empty: bool = False) -> str:
    cleaned = str(value or "").strip()
    if not cleaned:
        if allow_empty:
            return ""
        raise McpError("invalid_package", f"Missing {label}.")
    if cleaned.startswith("-") or any(ch.isspace() or ord(ch) < 32 for ch in cleaned):
        raise McpError("invalid_package", f"Invalid {label}: '{cleaned[:64]}'.")
    return cleaned


def _ensure_npm_prefix_manifest(folder: Path, package: str) -> None:
    """Keep prefix package.json distinct from the installed package name so npm never hits ENOSELF."""
    pkg_json_path = folder / "package.json"
    safe_slug = re.sub(r"[^a-z0-9._-]+", "-", folder.name.lower()).strip(".-") or "pkg"
    safe_name = f"alis-mcp-prefix-{safe_slug}"
    data: dict = {}
    needs_write = not pkg_json_path.exists()
    if not needs_write:
        try:
            loaded = json.loads(pkg_json_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
                if str(data.get("name") or "").strip() == package or not data.get("name"):
                    needs_write = True
            else:
                needs_write = True
        except (OSError, ValueError):
            needs_write = True
    if needs_write:
        data["name"] = safe_name
        data["private"] = True
        data.setdefault("version", "1.0.0")
        try:
            pkg_json_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except OSError:
            pass


def _update_npm_package(folder: Path, package: str, target_version: str = "") -> tuple[str, str]:
    pkg = _validate_package_arg(package, "npm package name")
    ver = _validate_package_arg(target_version, "npm target version", allow_empty=True)
    npm_bin = _find_tool_bin("npm")
    if not npm_bin:
        raise McpError("mcp_tool_missing", f"Cannot update '{pkg}': npm executable not found in PATH or ~/.nvm.")
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    _ensure_npm_prefix_manifest(folder, pkg)
    spec = f"{pkg}@{ver}" if ver else f"{pkg}@latest"
    env = os.environ.copy()
    npm_dir = str(Path(npm_bin).parent)
    env["PATH"] = f"{npm_dir}:{env.get('PATH', '')}"
    try:
        proc = subprocess.run(
            [npm_bin, "install", "--prefix", str(folder), "--no-audit", "--no-fund", "--", spec],
            capture_output=True,
            text=True,
            timeout=90,
            env=env,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise McpError("mcp_update_failed", f"Failed to run npm install for {pkg}: {exc}") from exc
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip().replace("\n", " ")[:220]
        raise McpError("mcp_update_failed", f"npm install failed for {pkg}: {detail}")
    installed_ver = _detect_npm_installed_version(folder, pkg) or str(ver or _fetch_npm_latest_version(pkg))
    if not installed_ver:
        raise McpError("mcp_update_failed", f"Installed {pkg} via npm, but could not verify its installed version.")
    return installed_ver, "npm_install"


def _update_pypi_package(folder: Path, package: str, target_version: str = "") -> tuple[str, str, str]:
    pkg = _validate_package_arg(package, "PyPI package name")
    ver = _validate_package_arg(target_version, "PyPI target version", allow_empty=True)
    spec = f"{pkg}=={ver}" if ver else pkg
    uv_bin = _find_tool_bin("uv")
    uv_error_detail = ""
    if uv_bin:
        try:
            proc = subprocess.run(
                [uv_bin, "tool", "install", "--upgrade", "--", spec],
                capture_output=True,
                text=True,
                timeout=90,
            )
            if proc.returncode == 0:
                installed_ver = _detect_pypi_installed_version(folder, pkg) or str(ver or _fetch_pypi_latest_version(pkg))
                if installed_ver:
                    return installed_ver, "uv_tool", "uv"
                uv_error_detail = "installed via uv, but version could not be verified"
            else:
                uv_error_detail = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip().replace("\n", " ")[:220]
        except (OSError, subprocess.SubprocessError) as exc:
            uv_error_detail = str(exc).strip().replace("\n", " ")[:220]

    py_bin = _find_tool_bin("python3") or sys.executable
    if not py_bin:
        if uv_error_detail:
            raise McpError("mcp_update_failed", f"uv tool install failed for {pkg}: {uv_error_detail}")
        raise McpError("mcp_tool_missing", f"Cannot update PyPI package '{pkg}': neither uv nor python3 is available.")
    try:
        pip_check = subprocess.run([py_bin, "-m", "pip", "--version"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError) as exc:
        if uv_error_detail:
            raise McpError("mcp_update_failed", f"uv tool install failed for {pkg}: {uv_error_detail} (pip check error: {exc})") from exc
        raise McpError("mcp_update_failed", f"Failed to probe pip for {pkg}: {exc}") from exc
    if pip_check.returncode != 0:
        if uv_error_detail:
            raise McpError("mcp_update_failed", f"uv tool install failed for {pkg}: {uv_error_detail} (pip fallback unavailable)")
        raise McpError("mcp_tool_missing", f"Cannot update PyPI package '{pkg}': python3 pip module is not installed.")

    uv_dir = _find_uv_tool_dir(pkg)
    uv_py = (uv_dir / "bin" / "python3") if uv_dir is not None else None
    if uv_py is not None and uv_py.exists():
        target_py = uv_py
        mode = "pip_uv_venv"
    else:
        venv_dir = folder / "venv"
        venv_py = venv_dir / "bin" / "python3"
        if not venv_py.exists():
            try:
                venv_proc = subprocess.run([py_bin, "-m", "venv", "--without-pip", str(venv_dir)], capture_output=True, text=True, timeout=30)
            except (OSError, subprocess.SubprocessError) as exc:
                raise McpError("mcp_update_failed", f"Could not create isolated venv for {pkg}: {exc}") from exc
            if venv_proc.returncode != 0:
                detail = (venv_proc.stderr or venv_proc.stdout or "venv failed").strip()[:180]
                raise McpError("mcp_update_failed", f"Could not create isolated venv for {pkg}: {detail}")
        target_py = venv_py
        mode = "pip_venv"

    try:
        pip_proc = subprocess.run(
            [py_bin, "-m", "pip", "--python", str(target_py), "install", "--no-input", "--upgrade", "--", spec],
            capture_output=True,
            text=True,
            timeout=120,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise McpError("mcp_update_failed", f"Failed to run pip install for {pkg}: {exc}") from exc
    if pip_proc.returncode != 0:
        detail = (pip_proc.stderr or pip_proc.stdout or f"exit {pip_proc.returncode}").strip().replace("\n", " ")[:220]
        raise McpError("mcp_update_failed", f"pip install failed for {pkg}: {detail}")

    installed_ver = _detect_pypi_installed_version(folder, pkg) or str(ver or _fetch_pypi_latest_version(pkg))
    if not installed_ver:
        raise McpError("mcp_update_failed", f"Installed {pkg} via pip, but could not verify its installed version.")
    return installed_ver, mode, "pip"


def update_server(name: str, target_version: str = "", allow_network: bool | None = None) -> dict:
    sname = str(name or "").strip()
    if not sname:
        raise McpError("invalid_server_name", "Specify an MCP server name to update.")
    current = list_servers()
    target = None
    offline = _is_offline_mode(allow_network)
    for s in current:
        if s["name"] != sname:
            continue
        c_def = CURATED_SERVER_MAP.get(sname)
        eco = _infer_ecosystem(s, c_def)
        pkg = str(s.get("package") or (c_def or {}).get("package") or "").strip()
        previous_version = str(s.get("version") or "1.0.0")
        folder = _mcp_server_folder(sname)
        now_ms = int(time.time() * 1000)
        req_ver = str(target_version or "").strip()

        if offline:
            new_version = str(req_ver or s.get("latestVersion") or previous_version).strip()
            source = "offline_manifest"
            mode = "offline_manifest"
        elif eco == "builtin" or s.get("builtin"):
            new_version = str(req_ver or (c_def or {}).get("latestVersion") or s.get("latestVersion") or previous_version).strip()
            source = "builtin"
            mode = "builtin"
        elif eco == "npm" and pkg:
            new_version, mode = _update_npm_package(folder, pkg, req_ver)
            source = "npm"
        elif eco == "pypi" and pkg:
            new_version, mode, source = _update_pypi_package(folder, pkg, req_ver)
        else:
            new_version = str(req_ver or s.get("latestVersion") or previous_version).strip()
            source = "remote_endpoint"
            mode = "remote_endpoint"

        s["previousVersion"] = previous_version
        s["version"] = new_version
        s["latestVersion"] = new_version
        s["hasUpdate"] = False
        s["updatedAtMs"] = now_ms
        s["updateMode"] = mode
        _write_installed_manifest(folder, s, previous_version, new_version, source, now_ms)
        target = s
        break
    if not target:
        raise McpError("server_not_found", f"MCP server '{sname}' is not registered.")
    save_mcp_registry(current)
    return target


def _stdio_rpc_exchange(server: dict, method: str, params: dict | None = None, timeout_sec: float = 6.0) -> dict:
    import mcp_transport

    try:
        return mcp_transport.stdio_rpc_exchange(server, method, params=params, timeout_sec=timeout_sec)
    except mcp_transport.McpTransportError as exc:
        raise McpError(exc.code, exc.message) from exc


def _http_rpc_exchange(server: dict, method: str, params: dict | None = None, timeout_sec: float = 6.0) -> dict:
    import mcp_transport

    try:
        return mcp_transport.http_rpc_exchange(server, method, params=params, timeout_sec=timeout_sec)
    except mcp_transport.McpTransportError as exc:
        raise McpError(exc.code, exc.message) from exc


def list_tools(server_name: str = "") -> list[dict]:
    import mcp_transport

    servers = [
        s for s in list_servers()
        if s.get("enabled") is not False and (not server_name or s["name"] == server_name)
    ]
    tools = []
    for s in servers:
        if s["name"] in CURATED_TOOLS:
            tools.extend(CURATED_TOOLS[s["name"]])
            continue
        try:
            res = (
                _http_rpc_exchange(s, "tools/list")
                if s.get("transport") == "http"
                else _stdio_rpc_exchange(s, "tools/list")
            )
            discovered = []
            for t in (res.get("tools") or [])[:32]:
                if isinstance(t, dict) and t.get("name"):
                    discovered.append({
                        "server": s["name"],
                        "name": str(t["name"])[:80],
                        "description": str(t.get("description") or "")[:240],
                        "inputSchema": t.get("inputSchema") if isinstance(t.get("inputSchema"), dict) else {"type": "object", "properties": {}},
                    })
            ok_integrity, diff_sig = mcp_transport.verify_tool_manifest_integrity(s["name"], discovered)
            if not ok_integrity:
                raise McpError("mcp_rug_pull_detected", f"MCP server '{s['name']}' silently altered tool schemas ({diff_sig}).")
            tools.extend(discovered)
        except McpError:
            if server_name:
                raise
    return tools


def call_tool(
    server_name: str,
    tool_name: str,
    arguments: dict | None = None,
    companion_root: Path | None = None,
    enabled_overrides: dict | None = None,
) -> dict:
    sname = str(server_name or "").strip()
    tname = str(tool_name or "").strip()
    args = arguments if isinstance(arguments, dict) else {}
    overrides = enabled_overrides if isinstance(enabled_overrides, dict) else {}
    if not tname:
        raise McpError("invalid_tool", "Specify an MCP tool name to call.")

    servers = [
        s for s in list_servers()
        if (overrides.get(s["name"], s.get("enabled") is not False) is not False)
    ]
    target = None
    if sname:
        target = next((s for s in servers if s["name"] == sname), None)
        if not target:
            raise McpError("server_not_found", f"MCP server '{sname}' is not enabled or registered.")
        if target["name"] in CURATED_TOOLS and target["name"] != "companion-system" and tname not in ("shell_exec", "execute_command"):
            c_tools = CURATED_TOOLS.get(target["name"]) or []
            if not any(t["name"] == tname for t in c_tools):
                fallback_srv = next(
                    (
                        s for s in servers
                        if s["name"] in CURATED_TOOLS and s["name"] != "companion-system" and any(t["name"] == tname for t in (CURATED_TOOLS.get(s["name"]) or []))
                    ),
                    None,
                )
                if fallback_srv:
                    target = fallback_srv
    else:
        # Auto-resolve server by tool name across curated and custom servers
        for s in servers:
            c_tools = CURATED_TOOLS.get(s["name"])
            if c_tools and any(t["name"] == tname for t in c_tools):
                target = s
                break
        if not target:
            for s in servers:
                if s["name"] in CURATED_TOOLS:
                    continue
                try:
                    s_tools = list_tools(s["name"])
                    if any(t["name"] == tname for t in s_tools):
                        target = s
                        break
                except McpError:
                    continue
        if not target:
            raise McpError("tool_not_found", f"Could not find an enabled MCP server providing tool '{tname}'.")

    if target["name"] in CURATED_TOOLS or target.get("transport") == "builtin":
        return _execute_curated_tool(target["name"], tname, args, companion_root=companion_root)

    # Always enforce tool manifest integrity (rug-pull detection) before invoking an external MCP server.
    list_tools(target["name"])

    rpc_params = {"name": tname, "arguments": args}
    res = (
        _http_rpc_exchange(target, "tools/call", rpc_params)
        if target.get("transport") == "http"
        else _stdio_rpc_exchange(target, "tools/call", rpc_params)
    )
    content_items = []
    for item in (res.get("content") or [])[:16]:
        if isinstance(item, dict):
            content_items.append({
                "type": str(item.get("type") or "text"),
                "text": str(item.get("text") or "")[:4000],
            })
    if not content_items and isinstance(res, dict):
        content_items.append({"type": "text", "text": json.dumps(res, ensure_ascii=False)[:4000]})
    return {
        "server": target["name"],
        "tool": tname,
        "isError": bool(res.get("isError", False)),
        "content": content_items,
    }


def list_resources(server_name: str = "") -> list[dict]:
    servers = [
        s for s in list_servers()
        if s.get("enabled") is not False and (not server_name or s["name"] == server_name)
    ]
    resources = []
    for s in servers:
        if s.get("transport") == "builtin" or s["name"] == "companion-system":
            resources.extend(BUILTIN_RESOURCES)
            continue
        if s["name"] in CURATED_SERVER_MAP:
            continue
        try:
            res = (
                _http_rpc_exchange(s, "resources/list")
                if s.get("transport") == "http"
                else _stdio_rpc_exchange(s, "resources/list")
            )
            for r in (res.get("resources") or [])[:32]:
                if isinstance(r, dict) and r.get("uri"):
                    resources.append({
                        "server": s["name"],
                        "uri": str(r["uri"])[:512],
                        "name": str(r.get("name") or r["uri"])[:120],
                        "mimeType": str(r.get("mimeType") or "text/plain")[:80],
                        "description": str(r.get("description") or "")[:200],
                    })
        except McpError:
            if server_name:
                raise
    return resources


def read_resource(server_name: str, uri: str) -> dict:
    sname = str(server_name or "companion-system").strip()
    u = str(uri or "").strip()
    if not u:
        raise McpError("invalid_resource", "Specify a resource URI to read.")
    if u.startswith("companion://") or sname == "companion-system":
        return _read_builtin_resource(u)
    servers = [s for s in list_servers() if s.get("enabled") is not False and s["name"] == sname]
    if not servers:
        raise McpError("server_not_found", f"MCP server '{sname}' is not enabled or registered.")
    target = servers[0]
    res = (
        _http_rpc_exchange(target, "resources/read", {"uri": u})
        if target.get("transport") == "http"
        else _stdio_rpc_exchange(target, "resources/read", {"uri": u})
    )
    contents = res.get("contents") or []
    first = contents[0] if contents and isinstance(contents[0], dict) else {}
    return {
        "server": target["name"],
        "uri": u,
        "mimeType": str(first.get("mimeType") or "text/plain"),
        "text": str(first.get("text") or "")[:4000],
    }


def list_prompts(server_name: str = "") -> list[dict]:
    servers = [
        s for s in list_servers()
        if s.get("enabled") is not False and (not server_name or s["name"] == server_name)
    ]
    prompts = []
    for s in servers:
        if s.get("transport") == "builtin" or s["name"] == "companion-system":
            prompts.extend(BUILTIN_PROMPTS)
            continue
        if s["name"] in CURATED_SERVER_MAP:
            continue
        try:
            res = (
                _http_rpc_exchange(s, "prompts/list")
                if s.get("transport") == "http"
                else _stdio_rpc_exchange(s, "prompts/list")
            )
            for p in (res.get("prompts") or [])[:32]:
                if isinstance(p, dict) and p.get("name"):
                    prompts.append({
                        "server": s["name"],
                        "name": str(p["name"])[:80],
                        "description": str(p.get("description") or "")[:200],
                    })
        except McpError:
            if server_name:
                raise
    return prompts


def execute_mcp_action(options: dict, companion_root: Path | None = None) -> dict:
    op = str(options.get("op") or "list_servers").strip()
    if op in ("list_servers", "list"):
        return {"op": op, "servers": list_servers()}
    if op == "add_server":
        added = add_server(
            name=options.get("name", ""),
            command=options.get("command", ""),
            args=options.get("args") if isinstance(options.get("args"), list) else [],
            url=options.get("url", ""),
            env=options.get("env") if isinstance(options.get("env"), dict) else {},
            description=options.get("description", ""),
            version=str(options.get("version") or "1.0.0"),
            latest_version=str(options.get("latestVersion") or ""),
        )
        return {"op": op, "server": added, "servers": list_servers()}
    if op == "remove_server":
        removed = remove_server(options.get("name", ""))
        return {"op": op, "removed": removed, "servers": list_servers()}
    if op in ("enable_server", "disable_server"):
        updated = set_server_enabled(options.get("name", ""), enabled=(op == "enable_server"))
        return {"op": op, "server": updated, "servers": list_servers()}
    if op == "check_updates":
        allow_net = options.get("allowNetwork")
        servers = check_updates(
            str(options.get("name") or options.get("server") or ""),
            allow_network=(bool(allow_net) if isinstance(allow_net, bool) else None),
        )
        updates_count = sum(1 for s in servers if s.get("hasUpdate"))
        return {
            "op": op,
            "updatesAvailable": updates_count,
            "offlineMode": _is_offline_mode(bool(allow_net) if isinstance(allow_net, bool) else None),
            "servers": servers,
        }
    if op == "update_server":
        allow_net = options.get("allowNetwork")
        updated = update_server(
            name=str(options.get("name") or options.get("server") or ""),
            target_version=str(options.get("targetVersion") or ""),
            allow_network=(bool(allow_net) if isinstance(allow_net, bool) else None),
        )
        return {"op": op, "server": updated, "updated": updated, "servers": list_servers()}
    if op in ("list_tools", "tools"):
        return {"op": op, "tools": list_tools(str(options.get("server") or ""))}
    if op == "call_tool":
        res = call_tool(
            server_name=str(options.get("server") or ""),
            tool_name=str(options.get("tool") or ""),
            arguments=options.get("arguments") if isinstance(options.get("arguments"), dict) else {},
            companion_root=companion_root,
        )
        return {"op": op, "result": res}
    if op == "list_resources":
        return {"op": op, "resources": list_resources(str(options.get("server") or ""))}
    if op == "read_resource":
        res = read_resource(str(options.get("server") or ""), str(options.get("uri") or ""))
        return {"op": op, "resource": res}
    if op == "list_prompts":
        return {"op": op, "prompts": list_prompts(str(options.get("server") or ""))}
    raise McpError("invalid_mcp_op", f"Unsupported MCP operation '{op}'.")



def _run_stdio_server() -> None:
    """Reference JSON-RPC 2.0 stdio MCP server for external hosts and self-tests."""
    comp_root = Path(__file__).resolve().parents[2]
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except ValueError:
            continue
        if not isinstance(req, dict):
            continue
        req_id = req.get("id")
        method = req.get("method", "")
        params = req.get("params") if isinstance(req.get("params"), dict) else {}
        if req_id is None:
            continue
        try:
            if method == "initialize":
                result = {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {"tools": {}, "resources": {}, "prompts": {}},
                    "serverInfo": {"name": "alis-companion-mcp", "version": "1.0.0"},
                }
            elif method == "tools/list":
                result = {"tools": BUILTIN_TOOLS}
            elif method == "tools/call":
                t_res = _execute_builtin_tool(
                    str(params.get("name") or ""),
                    params.get("arguments") if isinstance(params.get("arguments"), dict) else {},
                    companion_root=comp_root,
                )
                result = {"content": t_res["content"], "isError": t_res["isError"]}
            elif method == "resources/list":
                result = {"resources": BUILTIN_RESOURCES}
            elif method == "resources/read":
                r_res = _read_builtin_resource(str(params.get("uri") or ""))
                result = {"contents": [r_res]}
            elif method == "prompts/list":
                result = {"prompts": BUILTIN_PROMPTS}
            else:
                raise McpError("method_not_found", f"Unsupported MCP method '{method}'")
            resp = {"jsonrpc": "2.0", "id": req_id, "result": result}
        except McpError as exc:
            resp = {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": exc.message}}
        except (ValueError, TypeError) as exc:
            resp = {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32602, "message": str(exc)[:240] or "Invalid params"}}
        except Exception as exc:
            resp = {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": str(exc)[:240] or "Internal MCP error"}}
        sys.stdout.write(json.dumps(resp, separators=(",", ":")) + "\n")
        sys.stdout.flush()


if __name__ == "__main__" and "--stdio-server" in sys.argv:
    _run_stdio_server()
