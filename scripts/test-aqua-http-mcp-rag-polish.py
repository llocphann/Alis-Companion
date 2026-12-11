#!/usr/bin/env python3
"""Regression suite for HTTP/LM Studio error surfacing, real MCP checks/updater, RAG refresh, and UI pruning."""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE_ROOT = Path(__file__).resolve().parents[1]
COMPANION_ROOT = (
    (HERE_ROOT / "optional" / "alis-companion")
    if (HERE_ROOT / "optional" / "alis-companion" / "services" / "AquaMind.qml").is_file()
    else HERE_ROOT
)
ALIS_ROOT = (
    HERE_ROOT
    if (HERE_ROOT / "services" / "ai" / "AiTextSession.qml").is_file()
    else (HERE_ROOT.parent / "Alis")
)
SCRIPTS_AQUA = COMPANION_ROOT / "scripts" / "aqua"

if str(SCRIPTS_AQUA) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_AQUA))

import domain_rag
import local_mind
import mcp_client
import nexus_rag


class HttpMcpRagPolishTests(unittest.TestCase):
    def test_http_error_helper_and_session_wiring(self) -> None:
        helper_js = (ALIS_ROOT / "services" / "ai" / "AiHttpErrorHelper.js").read_text(encoding="utf-8")
        self.assertIn("function extractProviderError", helper_js)
        self.assertIn("function formatHttpError", helper_js)

        node_script = """
const fs = require('fs');
const src = fs.readFileSync(process.argv[1], 'utf8').replace(/^\\.pragma library\\s*/, '');
const api = new Function(src + '\\nreturn {extractProviderError, formatHttpError};')();

const lmErr = JSON.stringify({
  error: {
    message: 'Failed to load model "qwen4-35b-a3b". Error: Model loading was stopped due to insufficient system resources. Under the current settings, this model requires approximately 57.70 GB of memory, and continuing to load it would likely overload your system and cause it to freeze. If you think this is incorrect, you can adjust the model loading guardrails in settings.',
    type: 'invalid_request_error',
    param: 'model',
    code: null
  }
}, null, 2);

const outLm = api.formatHttpError(400, lmErr, '');
if (!outLm.includes('qwen4-35b-a3b') || !outLm.includes('57.70 GB') || !outLm.includes('guardrail') || outLm.length > 220) {
  throw new Error('Unexpected LM Studio error formatting: ' + outLm);
}

const out401 = api.formatHttpError(401, '{"error":{"message":"Incorrect API key provided"}}', '');
if (out401 !== 'HTTP 401: Incorrect API key provided') {
  throw new Error('Unexpected 401 output: ' + out401);
}

const outGemini = api.formatHttpError(400, JSON.stringify([{error: {code: 400, message: 'API key expired.'}}]), '');
if (outGemini !== 'HTTP 400: API key expired.') {
  throw new Error('Unexpected Gemini array output: ' + outGemini);
}

const outSse = api.formatHttpError(400, 'data: {"error":{"message":"Context length exceeded"}}\\ndata: [DONE]\\n', '');
if (outSse !== 'HTTP 400: Context length exceeded') {
  throw new Error('Unexpected SSE error output: ' + outSse);
}

const outEmpty = api.formatHttpError(502, '', 'The AI provider rejected this request. Check AI settings.');
if (outEmpty !== 'AI request failed (HTTP 502). Check AI settings.') {
  throw new Error('Unexpected fallback output: ' + outEmpty);
}
console.log('HTTP_HELPER_OK');
"""
        res = subprocess.run(
            ["node", "-e", node_script, str(ALIS_ROOT / "services" / "ai" / "AiHttpErrorHelper.js")],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("HTTP_HELPER_OK", res.stdout)

        for fname in ("AiTextSession.qml", "AiAgentSession.qml"):
            src = (ALIS_ROOT / "services" / "ai" / fname).read_text(encoding="utf-8")
            self.assertIn('import "AiHttpErrorHelper.js" as HttpErrorHelper', src)
            self.assertIn("HttpErrorHelper.formatHttpError(httpStatus, transport.errorBuffer, error)", src)
            self.assertIn("transport.errorBuffer", src)

        cloud_src = (COMPANION_ROOT / "modules" / "abyss" / "companion" / "AquaTalkCloud.qml").read_text(encoding="utf-8")
        self.assertIn("readonly property bool errorMirroredInToast:", cloud_src)
        self.assertIn('bubbleRow.errorMirroredInToast ? "Retry" : (bubbleRow.failedNoticeText + " · Retry")', cloud_src)
        self.assertIn("interval: toastBanner.isError ? 12000 : 4500", cloud_src)
        self.assertIn("maximumLineCount: toastBanner.isError ? 3 : 2", cloud_src)
        self.assertIn("toastBanner.needsSettingsShortcut", cloud_src)

    def test_local_provider_http_error_classifier(self) -> None:
        lps_path = ALIS_ROOT / "scripts" / "ai" / "local-provider-session.py"
        spec = importlib.util.spec_from_file_location("local_provider_session_mod", lps_path)
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        if str(lps_path.parent) not in sys.path:
            sys.path.insert(0, str(lps_path.parent))
        spec.loader.exec_module(mod)

        lm_json = json.dumps({
            "error": {
                "message": (
                    'Failed to load model "qwen4-35b-a3b". Error: Model loading was stopped due to '
                    "insufficient system resources. Under the current settings, this model requires "
                    "approximately 57.70 GB of memory, and continuing to load it would likely overload your system."
                )
            }
        }).encode("utf-8")
        out_lm = mod._classify_http_error(400, lm_json)
        self.assertIn("LM Studio blocked model load (HTTP 400): needs ~57.70 GB", out_lm)
        self.assertIn("guardrail", out_lm)
        self.assertIn("guardrail", local_mind._classify_local_http_error(400, lm_json))

        # Round-trip through AiHttpErrorHelper.js must not duplicate HTTP 400 prefix
        rt_script = (
            "const fs = require('fs');"
            "const src = fs.readFileSync(process.argv[1], 'utf8').replace(/^\\.pragma library\\s*/, '');"
            "const api = new Function(src + '\\nreturn {formatHttpError};')();"
            "console.log(api.formatHttpError(400, JSON.stringify({error:{message: process.argv[2]}}), ''));"
        )
        rt = subprocess.run(
            ["node", "-e", rt_script, str(ALIS_ROOT / "services" / "ai" / "AiHttpErrorHelper.js"), out_lm],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(rt.stdout.strip(), out_lm)

        self.assertIn(
            "context limit (HTTP 400)",
            mod._classify_http_error(400, b'{"error":{"message":"exceeds maximum context length 4096"}}'),
        )
        self.assertIn(
            "could not load the selected model (HTTP 404)",
            mod._classify_http_error(404, b'{"error":{"message":"No models loaded in runtime"}}'),
        )
        raw_secret = mod._classify_http_error(429, b"secret private provider prose")
        self.assertEqual(raw_secret, "Local provider rejected this request.")
        self.assertNotIn("secret", raw_secret)
        self.assertNotIn("private", raw_secret)

    def test_mcp_catalog_disk_detection_live_checks_and_updater(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aqua-mcp-polish-") as tmp:
            troot = Path(tmp)
            fake_home = troot / "home"
            fake_cfg = troot / "config"
            fake_state = troot / "state"
            fake_home.mkdir(parents=True)
            fake_cfg.mkdir(parents=True)
            fake_state.mkdir(parents=True)

            env_patch = {
                "HOME": str(fake_home),
                "XDG_CONFIG_HOME": str(fake_cfg),
                "XDG_STATE_HOME": str(fake_state),
            }
            with mock.patch.dict(os.environ, env_patch, clear=False):
                os.environ.pop("ALIS_MCP_OFFLINE", None)
                os.environ.pop("ALIS_TEST_ISOLATED", None)
                os.environ.pop("AQUA_TEST_ENDPOINT", None)

                # Verify real catalog packages & ecosystems
                by_name = {s["name"]: s for s in mcp_client.list_servers()}
                self.assertEqual(by_name["web-search-mcp"]["package"], "duckduckgo-mcp-server")
                self.assertEqual(by_name["web-search-mcp"]["ecosystem"], "pypi")
                self.assertEqual(by_name["fetch-mcp"]["package"], "mcp-server-fetch")
                self.assertEqual(by_name["fetch-mcp"]["ecosystem"], "pypi")
                self.assertEqual(by_name["computer-use-linux"]["package"], "@agent-sh/computer-use-linux")
                self.assertEqual(by_name["computer-use-linux"]["ecosystem"], "npm")

                # Unverified legacy installed.json (without source) & stale inflated state 1.3.0 must heal back to 0.7.64
                cul_dir = fake_state / "alis-companion" / "mcp" / "computer-use-linux"
                cul_dir.mkdir(parents=True, exist_ok=True)
                (cul_dir / "installed.json").write_text(
                    json.dumps({"name": "computer-use-linux", "version": "1.3.0"}),
                    encoding="utf-8",
                )
                mcp_client.save_mcp_registry([
                    {
                        "name": "web-search-mcp",
                        "package": "@nickclyde/duckduckgo-mcp-server",
                        "command": "npx",
                        "args": ["-y", "@nickclyde/duckduckgo-mcp-server"],
                    },
                    {
                        "name": "computer-use-linux",
                        "version": "1.3.0",
                        "latestVersion": "1.3.0",
                    },
                ])
                healed = {s["name"]: s for s in mcp_client.list_servers()}
                self.assertEqual(healed["computer-use-linux"]["version"], "0.7.64")
                self.assertEqual(healed["web-search-mcp"]["package"], "duckduckgo-mcp-server")
                self.assertEqual(healed["web-search-mcp"]["command"], "uvx")

                # Older real PyPI dist-info on disk must surface an available update
                graph_dist = fake_home / ".local/share/uv/tools/graphifyy/lib/python3.13/site-packages/graphifyy-0.9.97.dist-info"
                graph_dist.mkdir(parents=True)
                (graph_dist / "METADATA").write_text("Name: graphifyy\nVersion: 0.9.97\n", encoding="utf-8")
                with_disk = {s["name"]: s for s in mcp_client.list_servers()}
                self.assertEqual(with_disk["graphify-mcp"]["version"], "0.9.97")
                self.assertTrue(with_disk["graphify-mcp"]["hasUpdate"])

                # Mocked live npm & PyPI checks persist across registry reload
                class _FakeResp:
                    def __init__(self, obj: dict):
                        self._raw = json.dumps(obj).encode("utf-8")
                    def read(self, _n=-1):
                        return self._raw
                    def __enter__(self):
                        return self
                    def __exit__(self, *_args):
                        return False

                def _fake_urlopen(req, timeout=3.5):
                    url = req.full_url if hasattr(req, "full_url") else str(req)
                    if "registry.npmjs.org" in url and "computer-use-linux" in url:
                        return _FakeResp({"version": "0.7.70"})
                    if "pypi.org/pypi/graphifyy/json" in url:
                        return _FakeResp({"info": {"version": "0.9.140"}})
                    if "pypi.org/pypi/mcp-server-fetch/json" in url:
                        return _FakeResp({"info": {"version": "2026.12.6"}})
                    raise OSError("offline stub")

                with mock.patch.object(mcp_client.urllib.request, "urlopen", side_effect=_fake_urlopen):
                    checked = {s["name"]: s for s in mcp_client.check_updates(allow_network=True)}
                self.assertEqual(checked["computer-use-linux"]["latestVersion"], "0.7.70")
                self.assertTrue(checked["computer-use-linux"]["hasUpdate"])
                self.assertEqual(checked["computer-use-linux"]["checkSource"], "live_registry")
                self.assertEqual(checked["graphify-mcp"]["latestVersion"], "0.9.140")
                self.assertTrue(checked["graphify-mcp"]["hasUpdate"])

                reloaded = {s["name"]: s for s in mcp_client.list_servers()}
                self.assertEqual(reloaded["computer-use-linux"]["latestVersion"], "0.7.70")
                self.assertTrue(reloaded["computer-use-linux"]["hasUpdate"])

                # Failed npm install raises McpError without falsely marking server updated
                def _fail_npm(cmd, **_kw):
                    return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="ENOTFOUND network blocked")

                with mock.patch.object(mcp_client, "_find_tool_bin", side_effect=lambda t: "/usr/bin/npm" if t == "npm" else ""), \
                     mock.patch.object(mcp_client.subprocess, "run", side_effect=_fail_npm):
                    with self.assertRaises(mcp_client.McpError) as err_ctx:
                        mcp_client.update_server("computer-use-linux", allow_network=True)
                self.assertEqual(err_ctx.exception.code, "mcp_update_failed")
                still_pending = {s["name"]: s for s in mcp_client.list_servers()}
                self.assertTrue(still_pending["computer-use-linux"]["hasUpdate"])

                # Successful mocked npm install verifies node_modules package.json version
                def _ok_npm(cmd, **_kw):
                    pkg_json = cul_dir / "node_modules" / "@agent-sh" / "computer-use-linux" / "package.json"
                    pkg_json.parent.mkdir(parents=True, exist_ok=True)
                    pkg_json.write_text(json.dumps({"name": "@agent-sh/computer-use-linux", "version": "0.7.70"}), encoding="utf-8")
                    return subprocess.CompletedProcess(cmd, 0, stdout="added 1 package", stderr="")

                with mock.patch.object(mcp_client, "_find_tool_bin", side_effect=lambda t: "/usr/bin/npm" if t == "npm" else ""), \
                     mock.patch.object(mcp_client.subprocess, "run", side_effect=_ok_npm):
                    upd_cul = mcp_client.update_server("computer-use-linux", allow_network=True)
                self.assertEqual(upd_cul["version"], "0.7.70")
                self.assertEqual(upd_cul["updateMode"], "npm_install")
                self.assertFalse(upd_cul["hasUpdate"])
                cul_inst = json.loads((cul_dir / "installed.json").read_text(encoding="utf-8"))
                self.assertEqual(cul_inst["source"], "npm")

                # PyPI fallback using isolated venv + pip --python when uv is absent
                fetch_dir = fake_state / "alis-companion" / "mcp" / "fetch-mcp"
                def _ok_pip(cmd, **_kw):
                    if cmd[1:3] == ["-m", "pip"] and "--version" in cmd:
                        return subprocess.CompletedProcess(cmd, 0, stdout="pip 26.3", stderr="")
                    if cmd[1:3] == ["-m", "venv"]:
                        vpy = fetch_dir / "venv" / "bin" / "python3"
                        vpy.parent.mkdir(parents=True, exist_ok=True)
                        vpy.write_text("#!/bin/sh\n", encoding="utf-8")
                        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
                    if cmd[1:3] == ["-m", "pip"] and "install" in cmd:
                        assert cmd.index("--python") < cmd.index("install"), cmd
                        dinfo = fetch_dir / "venv" / "lib" / "python3.14" / "site-packages" / "mcp_server_fetch-2026.12.6.dist-info"
                        dinfo.mkdir(parents=True, exist_ok=True)
                        (dinfo / "METADATA").write_text("Name: mcp-server-fetch\nVersion: 2026.12.6\n", encoding="utf-8")
                        return subprocess.CompletedProcess(cmd, 0, stdout="Successfully installed", stderr="")
                    return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="unexpected")

                with mock.patch.object(mcp_client, "_find_tool_bin", side_effect=lambda t: "/usr/bin/python3" if t == "python3" else ""), \
                     mock.patch.object(mcp_client.subprocess, "run", side_effect=_ok_pip):
                    upd_fetch = mcp_client.update_server("fetch-mcp", allow_network=True)
                self.assertEqual(upd_fetch["version"], "2026.12.6")
                self.assertEqual(upd_fetch["updateMode"], "pip_venv")
                self.assertFalse(upd_fetch["hasUpdate"])

                # ALIS_MCP_OFFLINE=1 deterministic mode
                with mock.patch.dict(os.environ, {"ALIS_MCP_OFFLINE": "1"}, clear=False):
                    off_res = mcp_client.update_server("desktop-commander", target_version="0.3.9")
                self.assertEqual(off_res["updateMode"], "offline_manifest")
                self.assertEqual(off_res["version"], "0.3.9")

    def test_mcp_scoped_dist_tags_repeated_npm_update_and_error_guards(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aqua-mcp-enoself-") as tmp:
            troot = Path(tmp)
            fake_home = troot / "home"
            fake_cfg = troot / "config"
            fake_state = troot / "state"
            fake_home.mkdir(parents=True)
            fake_cfg.mkdir(parents=True)
            fake_state.mkdir(parents=True)
            env_patch = {
                "HOME": str(fake_home),
                "XDG_CONFIG_HOME": str(fake_cfg),
                "XDG_STATE_HOME": str(fake_state),
            }
            with mock.patch.dict(os.environ, env_patch, clear=False):
                os.environ.pop("ALIS_MCP_OFFLINE", None)
                os.environ.pop("ALIS_TEST_ISOLATED", None)

                # 1. Scoped npm package queries /-/package/{encoded}/dist-tags and reads "latest"
                seen_urls: list[str] = []

                class _DistTagResp:
                    def __init__(self, obj: dict):
                        self._raw = json.dumps(obj).encode("utf-8")
                    def read(self, _n=-1):
                        return self._raw
                    def __enter__(self):
                        return self
                    def __exit__(self, *_a):
                        return False

                def _fake_dist_tags(req, timeout=3.5):
                    url = req.full_url if hasattr(req, "full_url") else str(req)
                    seen_urls.append(url)
                    if "/-/package/@playwright%2Fmcp/dist-tags" in url:
                        return _DistTagResp({"latest": "0.0.55", "next": "0.0.56"})
                    raise OSError("unexpected url: " + url)

                with mock.patch.object(mcp_client.urllib.request, "urlopen", side_effect=_fake_dist_tags):
                    ver = mcp_client._fetch_npm_latest_version("@playwright/mcp")
                self.assertEqual(ver, "0.0.55")
                self.assertTrue(any("/-/package/@playwright%2Fmcp/dist-tags" in u for u in seen_urls))

                # 2. Repeated npm update (including healing a pre-existing legacy poisoned package.json) never triggers ENOSELF
                cul_dir = fake_state / "alis-companion" / "mcp" / "computer-use-linux"
                cul_dir.mkdir(parents=True, exist_ok=True)
                # Legacy poisoned package.json with colliding name
                (cul_dir / "package.json").write_text(
                    json.dumps({"name": "@agent-sh/computer-use-linux", "version": "0.7.64"}),
                    encoding="utf-8",
                )
                npm_calls: list[list[str]] = []

                def _strict_npm(cmd, **_kw):
                    npm_calls.append(list(cmd))
                    self.assertIn("--", cmd)
                    prefix_dir = Path(cmd[cmd.index("--prefix") + 1])
                    pjson = json.loads((prefix_dir / "package.json").read_text(encoding="utf-8"))
                    # Real npm throws ENOSELF if prefix package.json has same name as installed package
                    if pjson.get("name") == "@agent-sh/computer-use-linux":
                        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="npm error code ENOSELF")
                    self.assertTrue(pjson.get("private"))
                    target_spec = cmd[cmd.index("--") + 1]
                    ver_str = target_spec.rsplit("@", 1)[-1]
                    if ver_str == "latest":
                        ver_str = "0.7.72"
                    nm_pkg = prefix_dir / "node_modules" / "@agent-sh" / "computer-use-linux" / "package.json"
                    nm_pkg.parent.mkdir(parents=True, exist_ok=True)
                    nm_pkg.write_text(json.dumps({"name": "@agent-sh/computer-use-linux", "version": ver_str}), encoding="utf-8")
                    return subprocess.CompletedProcess(cmd, 0, stdout="added 1 package", stderr="")

                with mock.patch.object(mcp_client, "_find_tool_bin", side_effect=lambda t: "/usr/bin/npm" if t == "npm" else ""), \
                     mock.patch.object(mcp_client.subprocess, "run", side_effect=_strict_npm):
                    first = mcp_client.update_server("computer-use-linux", target_version="0.7.70", allow_network=True)
                    second = mcp_client.update_server("computer-use-linux", target_version="0.7.71", allow_network=True)
                self.assertEqual(first["version"], "0.7.70")
                self.assertEqual(second["version"], "0.7.71")
                self.assertEqual(len(npm_calls), 2)
                final_prefix_pkg = json.loads((cul_dir / "package.json").read_text(encoding="utf-8"))
                self.assertNotEqual(final_prefix_pkg.get("name"), "@agent-sh/computer-use-linux")

                # 3. Leading '-' package/version option injection is rejected
                with self.assertRaises(mcp_client.McpError) as bad_pkg_err:
                    mcp_client._update_npm_package(cul_dir, "--evil", "1.0.0")
                self.assertEqual(bad_pkg_err.exception.code, "invalid_package")
                with self.assertRaises(mcp_client.McpError) as bad_ver_err:
                    mcp_client._update_pypi_package(cul_dir, "mcp-server-fetch", "--index-url=http://bad")
                self.assertEqual(bad_ver_err.exception.code, "invalid_package")

                # 4. uv stderr is preserved when pip fallback is unavailable
                def _uv_fail_no_pip(cmd, **_kw):
                    if "uv" in cmd[0]:
                        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="uv error: TLS certificate verify failed")
                    if len(cmd) >= 3 and cmd[1:3] == ["-m", "pip"]:
                        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="No module named pip")
                    return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="unexpected")

                with mock.patch.object(mcp_client, "_find_tool_bin", side_effect=lambda t: f"/usr/bin/{t}" if t in ("uv", "python3") else ""), \
                     mock.patch.object(mcp_client.subprocess, "run", side_effect=_uv_fail_no_pip):
                    with self.assertRaises(mcp_client.McpError) as uv_err:
                        mcp_client._update_pypi_package(cul_dir, "mcp-server-fetch")
                self.assertIn("TLS certificate verify failed", uv_err.exception.message)

        # 5. AquaHelperReplyGuard accepts long structured error messages (up to 400 chars) and AquaMind extracts .message
        guard_js = (COMPANION_ROOT / "services" / "AquaHelperReplyGuard.js").read_text(encoding="utf-8")
        guard_body = "const PublicReply = { normalizeText: () => ({ ok: true }) };\n" + "\n".join(
            ln for ln in guard_js.splitlines()
            if not ln.strip().startswith(".pragma") and not ln.strip().startswith(".import")
        )
        node_probe = (
            guard_body
            + "\nconst longMsg = 'npm install failed: ' + 'x'.repeat(240);"
            + "\nconst raw = JSON.stringify({ok:false, error:{code:'mcp_update_failed', message:longMsg}});"
            + "\nconst out = parse('mcp_action', raw, 0);"
            + "\nif (out.ok !== false || out.malformed || out.error.message !== longMsg) { process.exit(2); }"
            + "\nconsole.log('GUARD_OK');"
        )
        rt = subprocess.run(["node", "-e", node_probe], capture_output=True, text=True, check=True)
        self.assertEqual(rt.stdout.strip(), "GUARD_OK")
        mind_src = (COMPANION_ROOT / "services" / "AquaMind.qml").read_text(encoding="utf-8")
        self.assertNotIn('const errMsg = String(parsed.error || "MCP action failed.");', mind_src)
        self.assertIn("errObj.message || errObj.code", mind_src)

    def test_rag_sync_all_heal_and_ui_pruning(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aqua-rag-polish-") as tmp:
            troot = Path(tmp)
            fake_home = troot / "home"
            fake_cfg = troot / "config"
            fake_state = troot / "state"
            vault = troot / "NexusVault"
            (fake_home / ".config/niri").mkdir(parents=True)
            fake_cfg.mkdir(parents=True)
            (fake_cfg / "alis").mkdir(parents=True)
            (fake_cfg / "alis" / "config.json").write_text(
                json.dumps({"todo": {"nexus": {"enabled": True, "vaultPath": str(vault)}}}),
                encoding="utf-8",
            )
            fake_state.mkdir(parents=True)
            vault.mkdir(parents=True)

            env_patch = {
                "HOME": str(fake_home),
                "XDG_CONFIG_HOME": str(fake_cfg),
                "XDG_STATE_HOME": str(fake_state),
                "ALIS_TEST_ISOLATED": "1",
            }
            with mock.patch.dict(os.environ, env_patch, clear=False):
                nexus_rag.clear_caches()
                # Seed manifest with stale domain_rag localPath
                man_path = domain_rag._manifest_path()
                man_path.parent.mkdir(parents=True, exist_ok=True)
                man_path.write_text(
                    json.dumps({
                        "version": 1,
                        "documents": {
                            "archlinux/local-llm-rocm-lmstudio": {
                                "domain": "archlinux",
                                "slug": "local-llm-rocm-lmstudio",
                                "localPath": "/stale/alis-companion/domain_rag/canonical/archlinux/local-llm-rocm-lmstudio.md",
                                "sha256": "deadbeef",
                            }
                        },
                    }),
                    encoding="utf-8",
                )

                res = local_mind.rag_action({
                    "action": "rag_action",
                    "op": "refresh_rag",
                    "allowNetwork": False,
                    "force": True,
                    "vaultPath": str(vault),
                })
                self.assertEqual(res["op"], "refresh_rag")
                self.assertTrue(res["nexusIndexed"])
                self.assertGreaterEqual(res["totalDocuments"], 10)

                healed_manifest = json.loads(man_path.read_text(encoding="utf-8"))
                lm_entry = healed_manifest["documents"]["archlinux/local-llm-rocm-lmstudio"]
                self.assertNotIn("/stale/alis-companion/", lm_entry["localPath"])
                self.assertTrue(Path(lm_entry["localPath"]).is_file())
                self.assertTrue((vault / "90_System/99_RAG/Canonical/archlinux/local-llm-rocm-lmstudio.md").is_file())
                nexus_rag.clear_caches()

        cfg_src = (COMPANION_ROOT / "modules" / "settings" / "CompanionConfig.qml").read_text(encoding="utf-8")
        self.assertIn('objectName: "aquaRefreshRagButton"', cfg_src)
        self.assertIn('enabled: !AquaMind.mcpCheckingUpdates', cfg_src)
        self.assertIn('readonly property bool isUpdating: AquaMind.isMcpServerUpdating(mcpCard.serverName)', cfg_src)
        self.assertNotIn("aquaSettingsModelAliasRow", cfg_src)
        self.assertNotIn("aquaToggleModelAliasButton", cfg_src)
        self.assertNotIn("modelAliasExpanded", cfg_src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
