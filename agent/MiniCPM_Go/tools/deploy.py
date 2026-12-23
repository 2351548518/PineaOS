"""Publish explicit artifacts only. Build Rust on the PC, link and test on the board."""

import argparse
import hashlib
import secrets
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from board import ROOT, HOST, connect, configure_key, paramiko, require_board


def run(t, cmd):
    c = t.open_session()
    c.set_combine_stderr(True)
    c.settimeout(240)
    c.exec_command(cmd)
    for line in c.makefile("rb"):
        print(line.decode("utf8", "replace").rstrip())
    if c.recv_exit_status():
        raise RuntimeError("Board command failed")
    c.close()


def release_inputs(*, offline=False):
    """Validate every file before contacting a board. Keep legacy destination names."""
    from layout import FRONTEND_PINS, frontend_pins, source_path
    from node_setup import ensure
    from hashlib import sha256

    sdk = ROOT.parents[1] / "desktop/PineaDesk" / "build" / "ax" / "include"
    headers = {
        "ax_global_type.h": "db16ab50282544aa8e4c5e7c55bd6713b0c4dc1921f8ff3d5aeaca85abce2488",
        "ax_vo_api.h": "b39f4bc64620174a87d53311425b37951ba25d1604587c03e0c879c7f7eedf60",
        "ax_sys_api.h": "7f8537110dab2f840c561db361217e9d11be976ac123cd1f7b87bc63f6dc30bc",
        "ax_pool_type.h": "403b07612b116f633a79ee3718c54478213cf1aa9621305e33a22ae080b97795",
        "ax_base_type.h": "1ade71f0acfdbaf7e8856479c272a5fc4aa747c61b6c0bc23c127c3da238ed2c",
    }
    for name, digest in headers.items():
        if sha256((sdk / name).read_bytes()).hexdigest() != digest:
            raise ValueError("SDK version mismatch: " + name)
    files = [
        "app/main.py",
        "app/app.yaml",
        "app/icon.png",
        "app/startup.png",
        "web/index.html",
        "web/ui.js",
        "native/main.cpp",
        "native/Makefile",
        "native/actions.hpp",
        "native/store.hpp",
        "native/admission_budget.hpp",
        "build/libruntime.a",
        "native/agent/main.cpp",
        "native/agent/sandbox/runner.cpp",
        "tools/install_shell.py",
        "native/terminal/main.cpp",
        "native/terminal/arithmetic.hpp",
        "native/terminal/formats.hpp",
        "native/terminal/text.hpp",
        "native/cli/main.cpp",
        "tests/test_terminal_native.py",
        "tests/qa_local.py",
        "app/harness.py",
        "app/schema.py",
        "app/live.py",
        "app/protocol.py",
        "app/voice.wav",
        "app/pinyin.txt",
        "app/gestures.py",
        "app/gesture_runner.py",
        "app/background.py",
        "app/buddy_cat.py",
        "app/buddy_cat.rgbz",
        "app/ambient_reply.py",
        "app/ambient_persona.py",
        "app/ambient_voice.py",
        "app/ambient_sensor.py",
        "tests/test_ambient_sensor.py",
        "tests/test_ambient_reply.py",
        "app/pet_peek.py",
        "app/pet_local.py",
        "app/pet_world.py",
        "app/pet_vision.py",
        "native/preview.cpp",
        "tests/test_pet_peek.py",
        "tests/pet_face_probe.py",
        "tests/test_pet_lab.py",
        "tests/test_pet_world.py",
        "tests/test_pet_vision.py",
        "tests/test_idle_gui.py",
        "app/productivity.py",
        "terminal_worker.py",
        "tests/test_terminal.py",
        "tests/test_pet.py",
        "tests/test_productivity.py",
        "worker.py",
        "tests/smoke.py",
        "tests/model_contracts.py",
        "tests/live_roundtrip.py",
        "tests/installed_chat.py",
        "tests/test_screen.py",
        "tests/test_startup.py",
        "tests/queue_check.py",
        "tests/background_probe.py",
        "tools/detach.py",
        "tools/install.py",
        "tools/remove.py",
        "app/media_diag.py",
        "app/console.py",
        "app/extensions.py",
        "app/team_worker.py",
        "app/community.json",
        "tests/test_extensions.py",
        "tests/test_studio.py",
        "tests/console_probe.py",
        "app/agents.py",
        "app/duplex.py",
        "native/plugin.c",
        "native/goaudio.cpp",
        "tests/test_agents.py",
        "tests/test_plugins.py",
        "tests/agents_device.py",
        "tests/test_duplex.py",
        "tests/aec_probe.py",
        "tests/test_community_ui.py",
        "app/node_plugins.py",
        "app/node_bundle.zip",
        "app/node_host.mjs",
        "app/agent_loop.py",
        "app/observe.py",
        "app/operator_scope.py",
        "app/goal_operator.py",
        "native/node_guard.c",
        "native/observe.c",
        "tests/test_node_plugins.py",
        "tests/test_agent_loop.py",
        "tests/test_observe.py",
        "tests/agent_loop_device.py",
        "tests/test_visual_task.py",
        "tests/test_goal_operator.py",
        "tests/test_operator_scope.py",
        "tests/goal_model_probe.py",
        "tests/test_node_cordis.py",
        "tools/node_pack.py",
        "tools/node_npm.py",
        "native/agent/mcp/setup.py",
        "native/agent/mcp/registry.json",
        "native/agent/mcp/server.mjs",
        "examples/measure.node.json",
        "tests/mcp.cpp",
        "tests/test_mcp_local.py",
        "native/agent/mcp/remote.mjs",
        "native/agent/mcp/remote-policy.json",
        "tools/install_mcp.py",
        "native/voice/bridge.cpp",
        "tests/test_mcp_remote.py",
        "tests/test_voice_native.py",
        "tools/activate_extensions.py",
        "app/sequence.py",
        "app/run_receipt.py",
        "app/workspace_run.py",
        "app/agent_context.py",
        "app/agent_store.py",
        "app/agent_memory.py",
        "app/agent_skills.py",
        "app/skill_packages.py",
        "tests/test_execution.py",
        "tests/test_action_sequence.py",
        "tests/test_worker_turns.py",
    ]
    # Explicit release inventory. tests/test_agent_modules.py checks include closure.
    files.extend(
        (
            "native/agent/context/app_profiles.hpp",
            "native/agent/context/app_registry.hpp",
            "native/agent/context/board_catalog.hpp",
            "native/agent/context/context.hpp",
            "native/agent/context/turn_context.hpp",
            "native/agent/context/discovery.hpp",
            "native/agent/context/environment.hpp",
            "native/agent/context/snapshot.hpp",
            "native/agent/context/terms.hpp",
            "native/agent/memory/recall.hpp",
            "native/agent/memory/records.hpp",
            "native/agent/models/map_network.hpp",
            "native/agent/models/media/arithmetic_check.hpp",
            "native/agent/models/media/coordinate.hpp",
            "native/agent/models/media/o5.hpp",
            "native/agent/models/media/reason.hpp",
            "native/agent/models/media/handoff.hpp",
            "native/agent/models/media/stages.hpp",
            "native/agent/models/model.hpp",
            "native/agent/models/registry.hpp",
            "native/agent/models/transport.hpp",
            "native/agent/planning/constraints.hpp",
            "native/agent/planning/frontier.hpp",
            "native/agent/planning/intent.hpp",
            "native/agent/planning/objective.hpp",
            "native/agent/planning/operands.hpp",
            "native/agent/planning/subgoals.hpp",
            "native/agent/runtime/checkpoint.hpp",
            "native/agent/runtime/dispatch.hpp",
            "native/agent/runtime/inputs.hpp",
            "native/agent/runtime/local.hpp",
            "native/agent/runtime/loop.hpp",
            "native/agent/runtime/policy.hpp",
            "native/agent/runtime/queue.hpp",
            "native/agent/runtime/recover.hpp",
            "native/agent/runtime/run.hpp",
            "native/agent/runtime/session.hpp",
            "native/agent/runtime/turns.hpp",
            "native/agent/sandbox/commands.hpp",
            "native/agent/sandbox/lua.hpp",
            "native/agent/sandbox/process.hpp",
            "native/agent/sandbox/repair.hpp",
            "native/agent/sandbox/program.hpp",
            "native/agent/sandbox/tools.hpp",
            "native/agent/sandbox/workspace.hpp",
            "native/agent/skills/discovery.hpp",
            "native/agent/skills/packages.hpp",
            "native/agent/tools/foreground.hpp",
            "native/agent/tools/mcp.hpp",
            "native/agent/tools/control_refs.hpp",
            "native/agent/tools/navigation.hpp",
            "native/agent/tools/photo.hpp",
            "native/agent/tools/program_tools.hpp",
            "native/agent/tools/screen.hpp",
            "native/agent/verification/admission.hpp",
            "native/agent/verification/audit.hpp",
            "native/agent/verification/delivery.hpp",
            "native/agent/verification/evidence.hpp",
            "native/agent/verification/list_condition.hpp",
            "native/agent/verification/predicate.hpp",
            "native/agent/verification/receipts.hpp",
            "native/agent/verification/command.hpp",
            "native/agent/verification/window_report.hpp",
            "native/agent/verification/windows.hpp",
        )
    )
    assets = [
        "skills/" + pkg + "/" + file
        for pkg, ref in (
            ("board-status", "readings"),
            ("screen", "navigation"),
            ("workspace", "files"),
        )
        for file in ("SKILL.md", "references/" + ref + ".md")
    ]
    assets.extend("samples/agent/" + item for item in ("red7.jpg", "blue2.jpg", "digit.pcm"))
    # Archived v53 tests run only on the host. Ship the real Rust input and
    # graphics tests to the isolated build tree instead of their old UI imports.
    host_only = set(
        (
            "test_pet_lab test_idle_gui test_terminal test_pet test_productivity "
            "test_screen test_startup test_studio test_agents test_plugins test_community_ui "
            "test_node_plugins test_agent_loop test_visual_task test_node_cordis test_execution "
            "test_action_sequence"
        ).split()
    )
    files = [f for f in files if not (f.startswith("tests/") and Path(f).stem in host_only)]
    files.extend(["tests/qa_ui_navigation.py", "build/ui53/ui53-tests"])
    files.append("build/ui53/go-ui53")
    files.extend(
        [
            "app/headless54.py",
            "app/bridge54.py",
            "app/attachments57.py",
            "app/workspace54.py",
            "app/productivity54.py",
            "app/addons54.py",
            "app/agent_tools54.py",
            "app/extension_tools54.py",
            "app/companion54.py",
            "app/lab54.py",
            "app/companion54.rgbz",
        ]
    )
    files.extend(["app/pinea_models.py", "app/pinea_device.py", "tools/check_clients.py"])
    sources = {name: source_path(ROOT, name) for name in files + assets}
    for client, canonical in (
        ("pinea_models.py", "models"),
        ("pinea_device.py", "hardware/clients"),
    ):
        payload = sources["app/" + client].read_bytes()
        if payload != (ROOT.parents[1] / canonical / client).read_bytes():
            raise ValueError(
                "Stale client " + client + ". Run tools/build/models.py from the PineaOS root"
            )
    # Keep the unit at the old staging location expected by tools/install.py.
    sources["minicpm-go.service"] = ROOT.parents[1] / "system/services/minicpm-go.service"
    pins = frontend_pins((ROOT.parents[1] / "desktop/PineaDesk/app/session.py").read_bytes())
    for name, keys in FRONTEND_PINS.items():
        digest = hashlib.sha256(sources[name].read_bytes()).hexdigest()
        if not any(pins.get(key) == digest for key in keys):
            raise ValueError("Native frontend release pins disagree: " + name)
    missing = [name for name, src in sources.items() if not src.is_file()]
    if missing:
        raise ValueError("Incomplete release: " + ", ".join(missing))
    return sources, sdk, headers, ensure(download=not offline)


def upload(t, stage, inputs):
    sources, sdk, headers, archive = inputs
    with paramiko.SFTPClient.from_transport(t) as sftp:
        sftp.mkdir(stage, 0o700)
        # Keep C++ relative includes intact. Only app/ uses the legacy flat layout.
        for d in sorted(
            {p.as_posix() for name in sources for p in Path(name).parents if p != Path(".")}
        ):
            sftp.mkdir(stage + "/" + d)
        for d in ("build/ax", "build/ax/include"):
            sftp.mkdir(stage + "/" + d)
        for name in headers:
            sftp.put(str(sdk / name), stage + "/build/ax/include/" + name)
        sftp.put(str(archive), stage + "/build/node24.tar.xz")
        for file, source in sources.items():
            sftp.put(str(source), stage + "/" + file, confirm=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--host", default=HOST)
    p.add_argument(
        "--with-key", action="store_true", help="Install personal MAP key for all MiniCPM models"
    )
    p.add_argument(
        "--key-only", action="store_true", help="Configure personal MAP key without reinstalling"
    )
    p.add_argument(
        "--check", action="store_true", help="Verify the local release inputs offline without SSH"
    )
    args = p.parse_args()
    if args.check:
        if args.key_only or args.with_key:
            p.error("--check cannot install a key")
        try:
            sources, _, headers, _ = release_inputs(offline=True)
        except (ValueError, OSError) as exc:
            p.error(f"{exc}. See README.md for local release inputs")
        print(f"Verified {len(sources)} release files, {len(headers)} headers and Node archive")
        raise SystemExit(0)
    try:
        require_board(args.host)
    except ValueError as exc:
        p.error(str(exc))
    if not args.key_only:
        subprocess.run([sys.executable, str(ROOT / "tools/rust_build.py")], check=True)
        subprocess.run([sys.executable, str(ROOT / "tools/build_ui.py"), "--test"], check=True)
        inputs = release_inputs()
    with connect(args.host) as t:
        if not args.key_only:
            stage = "/root/minicpm-go-stage-" + secrets.token_hex(5)
            client_digests = "".join(
                hashlib.sha256(inputs[0][name].read_bytes()).hexdigest() + "  " + name + "\\n"
                for name in ("app/pinea_models.py", "app/pinea_device.py", "tools/check_clients.py")
            )
            upload(t, stage, inputs)
            run(t, "set -e; cd " + stage + "; printf '" + client_digests + "' | sha256sum -c -")
            print("Source staging area:", stage)
            run(
                t,
                "set -e; cd "
                + stage
                + "; echo '1d72b6c0f94bed300f455af7a57c373b1b899cf6768c51176b336a200db5de31  build/node24.tar.xz' | sha256sum -c -; "
                "tar --no-same-owner -xJf build/node24.tar.xz -C build node-v24.24.0-linux-arm64/bin/node node-v24.24.0-linux-arm64/LICENSE; "
                "make -C native; cp native/libgoaudio.so native/libobserve.so native/libpreview.so native/libgo_voice52.so app/; "
                "chmod 0755 build/ui53/go-ui53 build/ui53/ui53-tests; build/ui53/ui53-tests --test-threads=1; python3 -IB tests/qa_ui_navigation.py; "
                "python3 -B tests/smoke.py; python3 -B tests/model_contracts.py; "
                'GO_TERMINAL="$PWD/native/go-terminal" python3 -B -m unittest discover -s tests; '
                "python3 -B tools/install.py",
            )
        if args.with_key or args.key_only:
            configure_key(t)
            print("Personal MAP key installed for independent voice and background models")
