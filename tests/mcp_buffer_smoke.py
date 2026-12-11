"""Real MCP buffered-image round trip with an explicitly synthetic frame source.

The temporary stdio launcher injects only the supported private worker test
seam. Production files are not modified. The real core, spawned supervisor,
session/privacy gates, JPEG evidence store and MCP image delivery all run.
No webcam, microphone, model call or sound is accessed.
"""
import asyncio
import base64
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))


def synthetic_worker(connection, config, parent_watch):
    """Only generates JPEG pixels; never calls VideoCapture or an audio API."""
    if os.environ.get("HARDWARE_AGENT_SYNTHETIC_BUFFER_SMOKE") != "1":
        raise AssertionError("Synthetic worker is restricted to this smoke-test launcher")
    import cv2
    from buffer_camera import _pack_frame
    try:
        sequence = 0
        while True:
            pixels = cv2.UMat(120, 160, cv2.CV_8UC3).get()
            pixels[:, :] = (sequence % 251, 80, 120)
            pixels[25:65, 20:65] = (20, 235, 60)
            cv2.putText(pixels, "SYNTHETIC", (4, 100), cv2.FONT_HERSHEY_SIMPLEX,
                        .45, (240, 240, 240), 1)
            ok, encoded = cv2.imencode(".jpg", pixels)
            if not ok:
                raise AssertionError("Synthetic JPEG encoding failed")
            captured_at = datetime.now(timezone.utc).isoformat()
            metadata = {"width": 160, "height": 120, "captured_at": captured_at,
                "backend": "SYNTHETIC_MCP_BUFFER_SMOKE", "camera_index": config["camera_index"],
                "synthetic_fixture": True, "frame_sequence": sequence,
                "quality": {"laplacian_variance": 100 + sequence},
                "timestamp_basis": "Synthetic host UTC; no exposure or physical camera.",
                "provenance": {"kind": "webcam_snapshot", "synthetic_fixture": True,
                    "backend": "SYNTHETIC_MCP_BUFFER_SMOKE", "root_captured_at": captured_at},
                "note": "Generated test pixels; no physical hardware was observed."}
            connection.send_bytes(_pack_frame({"jpeg_bytes": encoded.tobytes(), "metadata": metadata}))
            sequence += 1
            time.sleep(1 / config["fps"])
    except (EOFError, OSError):
        pass
    finally:
        connection.close()
        parent_watch.close()


def deny_physical_capture(*args, **kwargs):
    raise AssertionError("A physical camera path was attempted by a synthetic-only smoke test")


def silent_cue(enabled):
    if enabled:
        raise AssertionError("This smoke test must never enable its audible cue")
    return {"requested": False, "attempted": False, "heard_verified": False,
            "synthetic_test": True}


LAUNCHER = '''\
import os
from pathlib import Path
import sys

root = Path(os.environ["HARDWARE_AGENT_SMOKE_ROOT"])
sys.path.insert(0, str(root / "scripts"))
sys.path.insert(0, str(root / "tests"))

def main():
    import buffer_camera
    import mcp_server
    from mcp_buffer_smoke import synthetic_worker, deny_physical_capture, silent_cue
    # Fail closed if any unexpected still-capture fallback is introduced.
    mcp_server.agent.camera.capture_factory = deny_physical_capture
    buffer_camera._capture_cue = silent_cue
    mcp_server.agent._buffered_camera = buffer_camera.BufferedBenchCamera(
        mcp_server.agent.state_dir, worker_target=synthetic_worker)
    mcp_server.server.run(transport="stdio")

if __name__ == "__main__":
    main()
'''


def wire(result):
    return result.model_dump(mode="json", by_alias=True)


def payload(result):
    value = wire(result)
    assert not value.get("isError"), value
    if value.get("structuredContent") is not None:
        return value["structuredContent"]
    return json.loads(next(item["text"] for item in value["content"] if item["type"] == "text"))


def trace(mode, message):
    print(f"[synthetic MCP buffer smoke / {mode}] {message}", file=sys.stderr, flush=True)


async def run():
    import cv2
    from mcp.client import Client
    from mcp.client.stdio import StdioServerParameters

    expected_tools = json.loads((ROOT / "release.json").read_text(encoding="utf-8"))["mcp_tools"]
    scratch = Path.cwd() / "work" / "hardware-agent-tests"
    scratch.mkdir(parents=True, exist_ok=True)
    reports = []
    with tempfile.TemporaryDirectory(prefix="mcp-buffer-", dir=scratch) as temporary:
        temporary = Path(temporary)
        launcher = temporary / "synthetic_mcp_launcher.py"
        launcher.write_text(LAUNCHER, encoding="utf-8")
        for mode in ("2026-07-28", "legacy"):
            state = temporary / ("modern-state" if mode != "legacy" else "legacy-state")
            params = StdioServerParameters(command=sys.executable, args=[str(launcher)],
                env=dict(os.environ, HARDWARE_AGENT_STATE=str(state),
                         HARDWARE_AGENT_CAMERA_ENABLED="1", HARDWARE_AGENT_SMOKE_ROOT=str(ROOT),
                         HARDWARE_AGENT_SYNTHETIC_BUFFER_SMOKE="1"))
            trace(mode, "opening official SDK stdio client")
            async with Client(params, mode=mode, read_timeout_seconds=30) as client:
                trace(mode, "client connected")
                listing = await client.list_tools()
                trace(mode, "tool listing received")
                names = {tool.name for tool in listing.tools}
                assert len(names) == expected_tools, (len(names), expected_tools)
                assert {"start_camera_session", "inspect_camera_session", "stop_camera_session", "setup_camera_support",
                        "buffered_camera_status"}.issubset(names), names
                initial = payload(await client.call_tool("buffered_camera_status"))
                trace(mode, "initial status received without device access")
                assert initial["active"] is False
                started = None
                try:
                    invalid = wire(await client.call_tool("start_camera_session", {
                        "command": "please inspect this", "cue": False}))
                    assert invalid.get("isError") is True, invalid
                    trace(mode, "invalid camera command rejected")
                    assert not list(state.rglob("*.jpg"))
                    started = payload(await client.call_tool("start_camera_session", {
                        "command": "camera on", "camera_index": 0,
                        "idle_timeout_seconds": 30, "width": 160, "height": 120,
                        "buffer_seconds": 7, "fps": 3, "cue": False}))
                    sid = started["session"]["session_id"]
                    trace(mode, "synthetic camera buffer started")
                    assert started["session"]["camera_authorized"] is True
                    assert started["camera"]["active"] is True
                    assert started["continuous_model_awareness"] is False
                    assert not list(state.rglob("*.jpg")), "Background buffer must not save frames"
                    result = wire(await client.call_tool("inspect_camera_session", {
                        "session_id": sid, "duration_seconds": 2,
                        "max_frames": 3, "lookback_seconds": 1}))
                    assert not result.get("isError"), result
                    structured = result["structuredContent"]
                    trace(mode, "two-second multi-frame inspection received")
                    images = [item for item in result["content"] if item["type"] == "image"]
                    captures = structured["captures"]
                    assert 2 <= len(images) == len(captures) <= 3, result
                    assert structured["capture_cue"]["attempted"] is False
                    assert structured["continuous_model_awareness"] is False
                    assert structured["inspection_status"] == "selected_frames_obtained_requires_host_vision"
                    sequences, timestamps = [], []
                    for image, capture in zip(images, captures):
                        raw = base64.b64decode(image["data"], validate=True)
                        assert image["mimeType"] == "image/jpeg"
                        assert hashlib.sha256(raw).hexdigest() == capture["image_sha256"]
                        assert len(raw) == capture["image_bytes"]
                        assert capture["synthetic_fixture"] is True
                        assert capture["provenance"]["synthetic_fixture"] is True
                        assert capture["provenance"]["root_capture_id"] == capture["capture_id"]
                        assert capture["captured_at"] == capture["provenance"]["root_captured_at"]
                        assert capture["is_live"] is False
                        registered = Path(capture["image_path"]).resolve()
                        assert registered.parent == (state / "camera").resolve()
                        assert registered.read_bytes() == raw
                        decoded = cv2.imread(str(registered))
                        assert decoded.shape == (120, 160, 3)
                        sequence = capture["frame_sequence"]
                        assert abs(int(decoded[5, 5, 0]) - sequence % 251) < 8
                        assert abs(int(decoded[5, 5, 1]) - 80) < 8
                        assert abs(int(decoded[5, 5, 2]) - 120) < 8
                        sequences.append(sequence)
                        timestamps.append(capture["captured_at"])
                    assert sequences == sorted(set(sequences))
                    assert timestamps == sorted(timestamps)
                    assert len(list((state / "camera").glob("*.jpg"))) == len(captures)
                    assert not list(state.rglob("*.mp4"))
                    stopped = payload(await client.call_tool("stop_camera_session", {"command": "camera off"}))
                    trace(mode, "camera off received")
                    assert stopped["camera_authorized"] is False
                    assert stopped["camera"]["active"] is False
                    assert stopped["camera"]["memory_bytes"] == 0
                    status = payload(await client.call_tool("buffered_camera_status"))
                    assert status["active"] is False
                    forbidden = wire(await client.call_tool("inspect_camera_session", {"session_id": sid}))
                    assert forbidden.get("isError") is True, forbidden
                    assert not any(item["type"] == "image" for item in forbidden["content"])
                    assert len(list((state / "camera").glob("*.jpg"))) == len(captures)
                    session = payload(await client.call_tool("get_bench_session", {"session_id": sid}))
                    assert session["camera_authorized"] is False
                    trace(mode, "post-off inspection rejected; preparing client shutdown")
                    reports.append({"mode": mode, "selected_jpeg_images": len(images),
                        "two_second_inspection": "passed", "actual_pixels_hashes_and_provenance": "passed",
                        "no_images_persisted_before_explicit_inspection": True,
                        "camera_off_and_post_off_rejection": "passed"})
                finally:
                    if started is not None:
                        await client.call_tool("stop_camera_session", {"command": "camera off"})
            trace(mode, "client shutdown complete")
    print(json.dumps({"mcp_buffered_image_roundtrip": "passed", "synthetic_fixture": True,
                      "physical_camera_accessed": False, "microphone_accessed": False,
                      "capture_cue_played": False, "reports": reports}, indent=2))


def run_bounded():
    """An OS process boundary bounds SDK/native teardown as well as tool reads."""
    options = {"stdin": subprocess.PIPE}
    if os.name == "nt":
        options["creationflags"] = subprocess.CREATE_NO_WINDOW
    else:
        options["start_new_session"] = True
    process = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--child-run"], **options)
    job = None
    try:
        if os.name == "nt":
            from buffer_camera import _WindowsJob
            job = _WindowsJob(process.pid)
        # The child waits for this activation until its entire process tree is
        # in a kill-on-close scope; no SDK server can race ahead of assignment.
        process.communicate(b"run\n", timeout=55)
        if process.returncode:
            raise SystemExit(process.returncode)
    except subprocess.TimeoutExpired as exc:
        print("Synthetic MCP smoke exceeded its 55-second wall-clock bound; stopping its process tree.",
              file=sys.stderr, flush=True)
        if job is not None:
            job.close()
        elif os.name != "nt":
            os.killpg(process.pid, signal.SIGKILL)
        else:
            process.kill()
        process.communicate(timeout=3)
        raise SystemExit(1) from exc
    finally:
        if job is not None:
            job.close()
        if process.poll() is None:
            process.kill()
            process.wait(timeout=3)


if __name__ == "__main__":
    if sys.argv[1:] == ["--child-run"]:
        if sys.stdin.buffer.readline(16) != b"run\n":
            raise SystemExit("The bounded parent did not activate this smoke test")
        import faulthandler
        faulthandler.dump_traceback_later(35, repeat=False)
        try:
            asyncio.run(run())
        finally:
            faulthandler.cancel_dump_traceback_later()
    else:
        run_bounded()
