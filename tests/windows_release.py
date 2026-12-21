"""Smoke-test an extracted release in a dedicated Wine prefix and display."""

import base64
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image


def check_release(app, work):
    # Wine maps Z: to the host root. Keep tests out of the user's library.
    env = {**os.environ, "ATMOS_HOME": "Z:" + str(work / "library").replace("/", "\\")}
    cli = ["wine", app / "atmos-cli.exe"]

    def invoke(*args, data=None):
        response = subprocess.check_output([*cli, *args], input=data, cwd=work, env=env, timeout=40)
        return json.loads(response)

    starters = invoke("list")
    assert {s["id"] for s in starters} == {"last-train", "ember-cape", "far-side"}
    assert sorted(invoke("images")) == ["beacon.jpg", "orbit.jpg", "platform.jpg"]
    for kind in ["png", "jpeg", "webp"]:
        path = work / f"Test photo.{kind}"
        Image.new("RGB", (123, 85), "#2a5b30").save(path)
        scene = invoke("photo", path.name)
        scene["layers"] = [{"type": "rain"}, {"type": "clouds"}]
        invoke(
            "render",
            "-",
            "preview.png",
            "--width",
            "320",
            "--height",
            "200",
            data=json.dumps(scene).encode(),
        )
        assert Image.open(work / "preview.png").size == (320, 200)
    key = invoke("save", "-", data=json.dumps(scene).encode())["id"]
    assert invoke("toggle", key, "rain", "off")["updated"] == 1
    assert invoke("show", key)["layers"][0]["visible"] is False
    print("Photo imports, preview, save and rain toggle passed.", flush=True)

    asset = Path(__file__).resolve().parent / "fixtures/lantern-lake.glb"
    imported = invoke("model", "Z:" + str(asset).replace("/", "\\"))
    assert imported["layers"][0]["type"] == "world"
    lake = invoke("save", "-", data=json.dumps(imported).encode())["id"]
    koi = invoke("save", "Z:" + str(app / "examples/koi-pond.py").replace("/", "\\"))["id"]
    nodes = invoke("objects", "-", data=json.dumps(imported).encode())[0]
    assert nodes["point_lights"] and any(d["mode"] == "water" for d in nodes["nodes"])
    print("3D import and named object discovery passed.", flush=True)

    calls = []
    for entry in starters:
        for seconds in [0, 4]:
            calls.append(
                {
                    "jsonrpc": "2.0",
                    "id": len(calls),
                    "method": "tools/call",
                    "params": {"name": "preview", "arguments": {"scene": entry["id"], "time": seconds}},
                }
            )
    payload = b"".join(json.dumps(call).encode() + b"\n" for call in calls)
    lines = subprocess.check_output(
        [*cli, "mcp"], cwd=work, input=payload, env=env, timeout=90
    ).splitlines()
    assert len(lines) == len(calls)
    for i, entry in enumerate(starters):
        frames = []
        for j in range(2):
            reply = json.loads(lines[i * 2 + j])
            assert reply["id"] == i * 2 + j
            content = reply["result"]["content"][0]
            assert content["type"] == "image", content
            frame = base64.b64decode(content["data"])
            assert frame.startswith(b"\x89PNG")
            frames.append(frame)
        if entry["motion"] == "animated":
            assert frames[0] != frames[1], entry["id"]
        if entry["motion"] == "still":
            assert frames[0] == frames[1], entry["id"]
    print(f"MCP returned two valid samples for all {len(starters)} starter scenes.", flush=True)
    (work / "custom.py").write_text("def update(dt, wind): pass\ndef draw(ctx): pass\n")
    denied = subprocess.run(
        [*cli, "render", "custom.py", "unapproved.png"],
        cwd=work,
        env=env,
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert denied.returncode != 0 and b"Review this program" in denied.stderr, denied.stderr
    assert not (work / "unapproved.png").exists()
    print("Unapproved custom Python was blocked.", flush=True)

    shell = work / "fixture.exe"
    subprocess.run(
        [
            os.getenv("ZIG", "zig"),
            "cc",
            "-target",
            "x86_64-windows-gnu",
            "-Os",
            Path(__file__).with_name("windows_shell.c"),
            "-luser32",
            "-o",
            shell,
        ],
        check=True,
    )
    for mode in ["classic", "raised"]:
        with subprocess.Popen(["wine", shell, mode], env=env, cwd=work, stdout=subprocess.PIPE) as host:
            try:
                assert host.stdout.readline().strip() == b"ready"
                available = invoke("status")["monitors"]
                assert available and all(m["state"] == "stopped" for m in available)
                if len(available) >= 2:
                    one, two = [str(m["number"]) for m in available[:2]]
                    first = invoke("apply", "last-train", "--monitor", one)
                    assert first["monitors"][0]["id"] == "last-train"
                    assert first["monitors"][1]["state"] == "stopped"
                    request = {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/call",
                        "params": {
                            "name": "playback",
                            "arguments": {"action": "apply", "id": "ember-cape", "monitor": int(two)},
                        },
                    }
                    result = invoke("mcp", data=json.dumps(request).encode() + b"\n")
                    both = json.loads(result["result"]["content"][0]["text"])
                    assert [m["id"] for m in both["monitors"][:2]] == ["last-train", "ember-cape"]
                    invoke("pause", "--monitor", two)
                    copy = invoke("toggle", "last-train", "rain", "off")["id"]
                    changed = invoke("status")["monitors"]
                    assert changed[0]["id"] == copy and changed[0]["state"] == "playing"
                    assert changed[1]["id"] == "ember-cape" and changed[1]["state"] == "paused"
                    invoke("resume", "--monitor", two)
                    remaining = invoke("stop", "--monitor", one)["monitors"]
                    assert remaining[0]["state"] == "stopped" and remaining[1]["state"] == "playing"
                    print(f"Independent monitors passed in the {mode} test desktop.", flush=True)
                assert (
                    invoke("apply", lake, "--monitor", str(available[0]["number"]))["monitors"][0]["id"]
                    == lake
                )
                shared = invoke("apply", "far-side")
                assert shared["state"] == "playing"
                assert all(m["id"] == "far-side" for m in shared["monitors"])
                assert invoke("pause")["state"] == "paused"
                assert invoke("resume")["state"] == "playing"
                assert invoke("apply", koi)["id"] == koi
                assert invoke("status")["state"] == "playing"
            finally:
                invoke("stop")
            assert host.wait(timeout=10) == 0
            assert host.stdout.read().splitlines() == [b"wallpaper below icons", b"wallpaper detached"]
        print(f"Playback, icon order and removal passed in the {mode} test desktop.", flush=True)


if __name__ == "__main__":
    if not os.getenv("WINEPREFIX"):
        sys.exit("Set WINEPREFIX to a private test prefix and use an isolated display.")
    with tempfile.TemporaryDirectory() as tmp:
        check_release(Path(sys.argv[1]).resolve(), Path(tmp))
