#!/usr/bin/python3
"""Expose the dedicated second playback PCM only on the DP-audio boot profile."""
import hashlib
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

SINK = "tb710fu_monitor"
SPEAKER = "alsa_output.platform-sound.pro-output-0"
CARD = "LenovoTB710FU"
MIXER = "DISPLAY_PORT_RX_0 Audio Mixer MultiMedia2"
EXPECTED_BUILD_ID_HEX = (
    "040000001400000003000000474e5500"
    "c270156e5c876af53431c58e5540ea41aac956b4"
)
INITIAL_VOLUME = "20%"


def run(*args: str) -> str:
    proc = subprocess.run(
        args,
        text=True,
        capture_output=True,
        timeout=8,
        env={**os.environ, "LC_ALL": "C"},
    )
    if proc.returncode:
        raise RuntimeError(" ".join(args) + ": " + proc.stderr.strip())
    return proc.stdout.strip()


def pa(*args: str) -> str:
    return run("pactl", *args)


def am(*args: str) -> str:
    return run("amixer", "-c", CARD, *args)


def connected_edid() -> str | None:
    for connector in Path("/sys/class/drm").glob("card*-DP-1"):
        try:
            status = (connector / "status").read_text().strip()
            enabled = (connector / "enabled").read_text().strip()
            if status != "connected" or enabled != "enabled":
                continue
            edid = (connector / "edid").read_bytes()
        except OSError:
            continue
        # CEA-861 extension tag (0x02), byte 3 bit 6 indicates Basic Audio support.
        if any(
            edid[i] == 2 and (edid[i + 3] & 64)
            for i in range(128, len(edid) - 127, 128)
        ):
            return hashlib.sha256(edid).hexdigest()
    return None


def activate() -> str:
    controls = am("controls")
    if f"name='{MIXER}'" not in controls:
        raise RuntimeError(
            "DP mixer missing. Check device tree and AudioReach firmware."
        )
    am("cset", f"name={MIXER}", "1")
    match = re.search(
        r"numid=(\d+),iface=MIXER,name='stream1\.vol_ctrl1 MultiMedia2",
        controls,
    )
    if match:
        am("cset", f"numid={match.group(1)}", "8192")
    return pa(
        "load-module",
        "module-alsa-sink",
        f"device=hw:{CARD},1",
        f"sink_name={SINK}",
        "format=s16le",
        "rate=48000",
        "channels=2",
        "sink_properties=device.description=HDMI-DP-Monitor",
    )


def outputs() -> set[str]:
    return {line.split()[1] for line in pa("list", "short", "sinks").splitlines() if line.strip()}


def verify_runtime() -> bool:
    if not Path("/sys/firmware/devicetree/base/sound/dp0-dai-link").is_dir():
        return False
    note = Path("/sys/module/snd_q6apm/notes/.note.gnu.build-id")
    try:
        return note.read_bytes().hex() == EXPECTED_BUILD_ID_HEX
    except OSError:
        return False


def main() -> None:
    if not verify_runtime():
        return
    time.sleep(6)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))

    module: str | None = None
    try:
        for line in pa("list", "short", "modules").splitlines():
            parts = line.split()
            if (
                len(parts) > 2
                and parts[1] == "module-alsa-sink"
                and f"sink_name={SINK}" in parts
            ):
                module = parts[0]
    except (OSError, RuntimeError, subprocess.TimeoutExpired):
        module = None

    previous = SPEAKER
    active_edid: str | None = None
    lost = 0
    try:
        while True:
            try:
                edid = connected_edid()
                if edid:
                    lost = 0
                    names = outputs()
                    if (
                        module is not None
                        and active_edid is not None
                        and edid != active_edid
                    ):
                        if SINK in names:
                            pa("unload-module", module)
                        module = None
                        am("cset", f"name={MIXER}", "0")
                        time.sleep(0.4)
                        names = outputs()
                        print("Monitor changed, re-arming HDMI/DP audio", flush=True)
                    if SINK not in names:
                        previous = pa("get-default-sink")
                        module = activate()
                        time.sleep(0.6)
                        if SINK not in outputs():
                            pa("unload-module", module)
                            module = None
                            raise RuntimeError("ALSA node unavailable")
                        active_edid = edid
                        pa("set-sink-volume", SINK, INITIAL_VOLUME)
                        if previous in (SPEAKER, SINK, "auto_null", ""):
                            pa("set-default-sink", SINK)
                        print("HDMI/DP audio ready", flush=True)
                    elif active_edid is None:
                        active_edid = edid
                elif module is not None:
                    lost += 1
                    if lost >= 2:
                        current_outputs = outputs()
                        if (
                            pa("get-default-sink") == SINK
                            and previous in current_outputs
                            and previous != SINK
                        ):
                            pa("set-default-sink", previous)
                        if SINK in current_outputs:
                            pa("unload-module", module)
                        module = None
                        active_edid = None
                        am("cset", f"name={MIXER}", "0")
                        print("Monitor disconnected", flush=True)
            except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
                print(exc, flush=True)
                time.sleep(3)
            time.sleep(1.5)
    finally:
        try:
            current_outputs = outputs()
            if module is not None and SINK in current_outputs:
                if (
                    pa("get-default-sink") == SINK
                    and previous in current_outputs
                    and previous != SINK
                ):
                    pa("set-default-sink", previous)
                pa("unload-module", module)
        except (OSError, RuntimeError, subprocess.TimeoutExpired):
            pass
        try:
            am("cset", f"name={MIXER}", "0")
        except (OSError, RuntimeError, subprocess.TimeoutExpired):
            pass


if __name__ == "__main__":
    main()
