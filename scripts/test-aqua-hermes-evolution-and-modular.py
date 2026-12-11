#!/usr/bin/env python3
"""Regression suite for Hermes-inspired Companion upgrades:
- Track A: Closed-loop skill proposal synthesis, draft verification, approve/dismiss, and slash/RPC contracts.
- Track B: Confirmation-gated User Profile modeling, dialectic conflict detection, Nexus read-only distillation, and /profile.
- Track C: Modularization of `agent_runtime.py` into cohesive submodules with intact monkeypatches & 3-way daemon watchlist sync.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import sys
import tempfile
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
COMPANION_ROOT = (ROOT / "optional/alis-companion") if (ROOT / "optional/alis-companion/services").is_dir() else ROOT
SOURCE_ROOT = Path(os.environ.get("ALIS_COMPANION_SOURCE") or COMPANION_ROOT)
AQUA_DIR = (ROOT / "scripts/aqua") if (ROOT / "scripts/aqua/agent_runtime.py").is_file() else (COMPANION_ROOT / "scripts/aqua")
if str(AQUA_DIR) not in sys.path:
    sys.path.insert(0, str(AQUA_DIR))


def test_track_a_closed_loop_skill_synthesis() -> None:
    import agent_runtime
    import local_mind
    import skill_store

    with tempfile.TemporaryDirectory(prefix="aqua-hermes-a-") as td:
        tmp = Path(td)
        state_home = tmp / "state"
        cfg_home = tmp / "config"
        state_home.mkdir(parents=True, exist_ok=True)
        cfg_home.mkdir(parents=True, exist_ok=True)

        env_patch = {
            "HOME": str(tmp),
            "XDG_STATE_HOME": str(state_home),
            "XDG_CONFIG_HOME": str(cfg_home),
            "ALIS_TEST_ISOLATED": "1",
        }
        with mock.patch.dict(os.environ, env_patch, clear=False):
            # 1. Verify safety validator rejects secrets and destructive shell commands
            bad_secret = skill_store.verify_skill_draft(
                "---\nname: leaky-skill\ndescription: Bad skill\ntriggers: [\"leak\"]\n---\n# leaky\n## Workflow\n1. Use sk-1234567890abcdef123456\n",
                mode="create",
            )
            assert bad_secret["ok"] is False and bad_secret["errors"]

            bad_rm = skill_store.verify_skill_draft(
                "---\nname: danger-skill\ndescription: Dangerous command test\ntriggers: [\"danger\"]\n---\n# danger\n## Workflow\n1. Run rm -rf / now\n",
                mode="create",
            )
            assert bad_rm["ok"] is False and bad_rm["errors"]

            bad_short_patch = skill_store.verify_skill_draft(mode="patch", patch_note="too short")
            assert bad_short_patch["ok"] is False

            # 2. Two recurring multi-step reflections automatically produce a pending create proposal (NEVER auto-installed)
            steps = [
                {"toolName": "code_search", "status": "completed"},
                {"toolName": "read_file", "status": "completed"},
                {"toolName": "run_project_tests", "status": "completed"},
            ]
            r1 = skill_store.auto_reflect_run(
                prompt="Audit arch config build workflow in repo",
                status="completed",
                summary="Searched, read config, ran tests.",
                steps=steps,
                companion_root=ROOT,
                now_ms=1_700_000_001_000,
            )
            assert r1["reflected"] is True
            assert skill_store.list_skill_proposals(status="pending") == []

            r2 = skill_store.auto_reflect_run(
                prompt="Verify arch config build workflow cleanly",
                status="completed",
                summary="Repeated workflow succeeded.",
                steps=steps,
                companion_root=ROOT,
                now_ms=1_700_000_002_000,
            )
            assert r2["reflected"] is True
            pending_create = skill_store.list_skill_proposals(status="pending")
            assert len(pending_create) == 1, f"Expected 1 create proposal, got: {pending_create}"
            c_prop = pending_create[0]
            assert c_prop["mode"] == "create"
            assert c_prop["status"] == "pending"
            assert c_prop["occurrences"] >= 2
            assert c_prop["verification"]["ok"] is True
            # Crucially NOT installed into user skills yet
            assert not (state_home / "alis-companion/skills" / c_prop["skillName"]).exists()

            # 3. Error recovery on an existing user skill produces a pending `patch` proposal
            user_sk = skill_store.create_skill(
                name="custom-validator",
                description="Custom repository validation runner",
                instructions="# custom-validator\n\n## Workflow\n1. Execute validate.py.\n",
                triggers=["custom-validator"],
            )
            assert user_sk["name"] == "custom-validator"
            r3 = skill_store.auto_reflect_run(
                prompt="Run custom-validator after fixing path",
                status="completed",
                summary="Recovered after path mismatch.",
                steps=[
                    {"toolName": "run_command", "status": "failed"},
                    {"toolName": "edit_file", "status": "completed"},
                    {"toolName": "run_project_tests", "status": "completed"},
                ],
                matched_skills=[user_sk],
                companion_root=ROOT,
                now_ms=1_700_000_003_000,
            )
            assert r3["recoveryNote"].startswith("Recovered after run_command")
            pending_all = skill_store.list_skill_proposals(status="pending")
            patch_props = [p for p in pending_all if p["mode"] == "patch" and p["skillName"] == "custom-validator"]
            assert len(patch_props) == 1, f"Expected patch proposal for custom-validator, got: {pending_all}"
            p_prop = patch_props[0]
            assert p_prop["verification"]["ok"] is True

            # 4. Autonomous LLM tool execution refuses `approve_proposal`
            tool_block = agent_runtime._execute_llm_tool_call(
                {"name": "skill_manage", "arguments": {"action": "approve_proposal", "proposal_id": c_prop["id"]}},
                {},
                ROOT,
                1_700_000_004_000,
            )
            assert "explicit user confirmation" in tool_block.lower()
            assert len(skill_store.list_skill_proposals(status="pending")) == 2

            # 5. Approve `create` proposal via `/skills approve <id>` and dismiss `patch` proposal via `/skills dismiss <id>`
            list_turn = local_mind.dispatch({"action": "agent_turn", "prompt": "/skills proposals", "persistHistory": False})
            assert list_turn["handled"] is True and c_prop["id"] in list_turn["text"]

            app_turn = local_mind.dispatch({"action": "agent_turn", "prompt": f"/skills approve {c_prop['id']}", "persistHistory": False})
            assert app_turn["handled"] is True and c_prop["skillName"] in app_turn["text"]
            installed = skill_store.inspect_skill(c_prop["skillName"], ROOT)
            assert installed["source"] == "user"

            dis_turn = local_mind.dispatch({"action": "agent_turn", "prompt": f"/skills dismiss {p_prop['id']}", "persistHistory": False})
            assert dis_turn["handled"] is True
            assert skill_store.list_skill_proposals(status="pending") == []

            # Dismissed proposal does not silently resurrect on scan
            rescan = skill_store.synthesize_proposals_from_reflections(companion_root=ROOT, now_ms=1_700_000_005_000)
            assert rescan == []
            assert skill_store.list_skill_proposals(status="pending") == []

            status_res = local_mind.dispatch({"action": "agent_status", "nowMs": 1_700_000_006_000})
            assert "skillProposals" in status_res and isinstance(status_res["skillProposals"], list)


def test_track_b_context_aware_user_profile() -> None:
    import local_mind
    import memory_store
    import prompt_assembler
    import user_profile_store

    with tempfile.TemporaryDirectory(prefix="aqua-hermes-b-") as td:
        tmp = Path(td)
        state_home = tmp / "state"
        cfg_home = tmp / "config"
        state_home.mkdir(parents=True, exist_ok=True)
        cfg_home.mkdir(parents=True, exist_ok=True)

        env_patch = {
            "HOME": str(tmp),
            "XDG_STATE_HOME": str(state_home),
            "XDG_CONFIG_HOME": str(cfg_home),
            "ALIS_TEST_ISOLATED": "1",
        }
        with mock.patch.dict(os.environ, env_patch, clear=False):
            # 1. Opt-out guard: memory_enabled=False does zero extraction
            off_obs = user_profile_store.observe_turn_for_profile(
                "Tôi dùng Arch Linux, Niri và Rust cargo test ngắn gọn",
                memory_enabled=False,
                now_ms=1_700_000_010_000,
            )
            assert off_obs == []
            assert user_profile_store.get_profile_summary()["pending"] == []

            # 2. Observation proposes ONLY pending traits (NEVER confirmed until user approves)
            obs = user_profile_store.observe_turn_for_profile(
                "Hãy kiểm tra Niri config trên Arch Linux bằng Python ngắn gọn thôi",
                memory_enabled=True,
                now_ms=1_700_000_011_000,
            )
            assert len(obs) >= 3
            assert all(t["status"] == "pending" for t in obs)
            assert user_profile_store.render_prompt_profile(query="Niri", enabled=True) == ""

            # 3. Secret & PII scrubbing blocks tokens/emails
            assert user_profile_store.propose_trait(
                "constraints",
                "secret_key",
                "API key is sk-abcdef1234567890abcdef",
                now_ms=1_700_000_012_000,
            ) is None
            assert user_profile_store.propose_trait(
                "communication",
                "contact",
                "Email user@example.com for alerts",
                now_ms=1_700_000_012_500,
            ) is None

            # 4. Confirm trait -> appears in prompt renderer (unless enabled=False)
            style_trait = next(t for t in obs if t["key"] == "reply_style")
            os_trait = next(t for t in obs if t["key"] == "linux_distro")
            conf_style = user_profile_store.confirm_trait(style_trait["id"], now_ms=1_700_000_013_000)
            assert conf_style["status"] == "confirmed"
            rendered = user_profile_store.render_prompt_profile(query="ngắn gọn", enabled=True)
            assert "Prefers concise, direct answers" in rendered
            assert os_trait["value"] not in rendered  # pending trait MUST NOT leak into prompt!
            assert user_profile_store.render_prompt_profile(query="ngắn gọn", enabled=False) == ""

            # 5. Reject trait creates tombstone & prevents identical re-proposal
            user_profile_store.reject_trait(os_trait["id"], now_ms=1_700_000_014_000)
            re_proposed = user_profile_store.propose_trait(
                "tools_and_os",
                "linux_distro",
                "Uses Arch Linux desktop environment",
                now_ms=1_700_000_014_500,
            )
            assert re_proposed is None

            # 6. Dialectic conflict detection: contradicting preference stays pending with `conflictsWith`, supersedes on confirm
            shift = user_profile_store.observe_turn_for_profile(
                "Lần này hãy giải thích chi tiết từng bước giúp mình",
                memory_enabled=True,
                now_ms=1_700_000_015_000,
            )
            shift_style = next(t for t in shift if t["key"] == "reply_style")
            assert shift_style["status"] == "pending"
            assert shift_style["conflictsWith"] == conf_style["id"]
            assert shift_style["previousValue"] == conf_style["value"]
            # Confirmed value remains unchanged until confirmed!
            assert "Prefers concise" in user_profile_store.render_prompt_profile(enabled=True)

            user_profile_store.confirm_trait(shift_style["id"], now_ms=1_700_000_016_000)
            rendered_after = user_profile_store.render_prompt_profile(enabled=True)
            assert "detailed step-by-step" in rendered_after
            assert "Prefers concise" not in rendered_after

            # 7. Prompt assembler wraps user_profile inside <untrusted_data>, preserving static system prefix
            msgs_plain = prompt_assembler.assemble_messages(
                system_persona="Static system",
                user_prompt="Hello",
            )
            msgs_prof = prompt_assembler.assemble_messages(
                system_persona="Static system",
                user_prompt="Hello",
                user_profile_context=rendered_after,
            )
            assert msgs_plain[0]["content"] == msgs_prof[0]["content"] == "Static system"
            assert '<untrusted_data source="user_profile">' in msgs_prof[-1]["content"]
            assert "detailed step-by-step" in msgs_prof[-1]["content"]

            # 8. Read-only distill from isolated memories + mocked Nexus overview
            memory_store.remember_confirmed(text="Always write modular helpers with unit tests", scope="shared", consent=True)
            fake_nx = {
                "ok": True,
                "vaultName": "DemoVault",
                "tags": [
                    {"name": "quickshell", "count": 5},
                    {"name": "private", "count": 99},
                    {"name": "rust", "count": 4},
                ],
            }
            with mock.patch("nexus_rag.get_nexus_overview", return_value=fake_nx):
                distilled = local_mind.dispatch({"action": "profile_action", "op": "refresh_candidates", "memoryEnabled": True})
                assert distilled["op"] == "refresh_candidates"
                pend_vals = [t["value"] for t in distilled["profile"]["pending"]]
                assert any("modular helpers" in v for v in pend_vals)
                assert any("#quickshell" in v and "private" not in v for v in pend_vals)

            # 9. End-to-end `/profile` slash command + `agent_status.userProfile`
            set_turn = local_mind.dispatch({"action": "agent_turn", "prompt": "/profile set tech_stack: TypeScript and QML", "persistHistory": False, "memoryEnabled": True})
            assert set_turn["handled"] is True and set_turn["intent"] == "profile_manage"
            assert "TypeScript and QML" in set_turn["text"]

            show_turn = local_mind.dispatch({"action": "agent_turn", "prompt": "/profile", "persistHistory": False})
            assert show_turn["handled"] is True and "TypeScript and QML" in show_turn["text"]

            status_res = local_mind.dispatch({"action": "agent_status", "nowMs": 1_700_000_017_000})
            assert "userProfile" in status_res
            assert any("TypeScript and QML" in t["value"] for t in status_res["userProfile"]["confirmed"])


def test_track_c_modularization_and_three_way_daemon_sync() -> None:
    import agent_clarification
    import agent_intent
    import agent_runtime
    import agent_swarm_orchestrator
    import agent_turn_handlers
    import companion_daemon
    import daemon_call

    # 1. Monolith reduction verification (< 6000 lines vs original 12,780)
    ar_lines = (AQUA_DIR / "agent_runtime.py").read_text(encoding="utf-8").splitlines()
    assert len(ar_lines) < 6000, f"agent_runtime.py still too large: {len(ar_lines)} lines"

    # 2. Submodules & backwards-compatible re-exports + shared mutable cache identity
    assert agent_runtime._ATTACHMENT_CACHE is agent_intent._ATTACHMENT_CACHE
    for attr in (
        "classify_intent",
        "classify_prompt_model_role",
        "detect_language",
        "resolve_file_attachments_and_mentions",
        "_wants_all_or_hidden",
        "_generate_task_clarification",
        "_format_reply",
        "delegate_subagent",
        "run_swarm_mission",
        "execute_swarm_action",
        "assess_task_scale_for_subagents",
    ):
        assert hasattr(agent_runtime, attr), f"Missing compatibility re-export {attr}"

    # 3. Monkeypatch preservation through `_rt` delegation
    custom_reply = {"text": "intercepted", "status": "completed", "language": "en"}
    with mock.patch.object(agent_runtime, "_format_reply", return_value=custom_reply) as m_fmt, \
         mock.patch.object(agent_runtime, "finish_run") as m_fin, \
         mock.patch.object(agent_runtime, "_persist_turn_to_history", return_value=(0, 0, False)):
        ctx = agent_turn_handlers.TurnContext(
            prompt="/profile",
            folded_prompt="/profile",
            lang="en",
            intent={"kind": "profile_manage", "language": "en"},
            kind="profile_manage",
            options={"memoryEnabled": True},
            session_ctx={},
            companion_root=ROOT,
            host_root=ROOT,
            now_ms=1_700_000_020_000,
            persist_history=False,
            allow_screenshot=False,
            sudo_password_opt="",
            reconciled=[],
            attached_info={"files": [], "contextMarkdown": ""},
            run_id="run_test",
        )
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.dict(os.environ, {"XDG_STATE_HOME": td}, clear=False):
                out = agent_turn_handlers.handle_governance_turn(agent_runtime, ctx)
                assert out is not None and out["text"] == "intercepted"
                assert m_fmt.called and m_fin.called

    # 4. Strict 3-way CORE_MTIME_FILES equality check across daemon, call shim, and Rust daemon_client.rs
    rs_path = SOURCE_ROOT / "native/alis-companiond/src/daemon_client.rs"
    if rs_path.is_file():
        rs_src = rs_path.read_text(encoding="utf-8")
        m = re.search(r"pub const CORE_MTIME_FILES:\s*&\[&str\]\s*=\s*&\[(.*?)\];", rs_src, re.DOTALL)
        assert m, "CORE_MTIME_FILES not found in daemon_client.rs"
        rs_files = tuple(re.findall(r'"([^"]+)"', m.group(1)))
        assert companion_daemon._CORE_MTIME_FILES == daemon_call._CORE_MTIME_FILES == rs_files
    else:
        rs_files = companion_daemon._CORE_MTIME_FILES
        assert companion_daemon._CORE_MTIME_FILES == daemon_call._CORE_MTIME_FILES
    for required_mod in (
        "agent_intent.py",
        "agent_clarification.py",
        "agent_swarm_orchestrator.py",
        "agent_turn_handlers.py",
        "user_profile_store.py",
    ):
        assert required_mod in rs_files
        assert (AQUA_DIR / required_mod).is_file()

    # 5. AquaHelperReplyGuard.js contains profile_action + new skill_action proposal ops
    guard_src = (COMPANION_ROOT / "services/AquaHelperReplyGuard.js").read_text(encoding="utf-8")
    for tok in ("profile_action", "list_proposals", "propose_from_reflections", "approve_proposal", "dismiss_proposal"):
        assert tok in guard_src, f"Missing token {tok} in AquaHelperReplyGuard.js"


def main() -> None:
    test_track_a_closed_loop_skill_synthesis()
    test_track_b_context_aware_user_profile()
    test_track_c_modularization_and_three_way_daemon_sync()
    print("AQUA_HERMES_EVOLUTION_MODULAR_PASS trackA_proposals trackB_userProfile trackC_modularRuntime")


if __name__ == "__main__":
    main()
