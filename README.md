# Robot Hardware Hub (`remote-control` branch)

End-to-end remote-controlled robotics pipeline connecting an **Arduino UNO R4 Minima** + **HW-130 (L293D v1) Motor Shield**, a **Pixel 4a** (Android USB OTG + camera), and a **Mac Host Server** over **Tailscale**.

## Architecture

- **Arduino UNO R4 Minima (`arduino:renesas_uno:minima`) + HW-130 Motor Shield (`M1`, `M2`)**
  - Runs [`arduino-firmware/nano_controller/nano_controller.ino`](arduino-firmware/nano_controller/nano_controller.ino) over USB CDC-ACM (`115200` baud).
  - **No `AFMotor.h`:** AVR-only registers do not compile on the Renesas RA4M1 UNO R4. The firmware drives the shield's 74HC595 shift register directly (`LATCH=12`, `CLK=4`, `ENABLE=7` active LOW, `DATA=8`, `MSBFIRST`) and uses hardware PWM (`M1_PWM=11`, `M2_PWM=3`) with direction bits `M1_A=2`, `M1_B=3`, `M2_A=1`, `M2_B=4`.
  - **Motor & Safety Commands:**
    - `DRIVE <m1> <m2> [ttl_ms]` — signed speeds `-255..255` with a non-blocking 50 ms reverse dead-time and dead-man's watchdog (`ttl_ms` clamped `100..5000` ms, default `650` ms).
    - `STOP` — immediate motor stop.
    - `FWD [speed] [ttl]`, `BACK [speed] [ttl]`, `LEFT [speed] [ttl]`, `RIGHT [speed] [ttl]`, `MOTOR <1|2> <speed> [ttl]`.
    - Also retains `PING`, `INFO`, `STATUS`, `LED ON/OFF/TOGGLE`, `BLINK <ms>`, `STREAM ON/OFF`, `PIN <2-13> <HIGH|LOW|READ>`, and `PWM <pin> <0-255>`.
- **Pixel 4a Android App ("Arduino OTG Hub")** (`android-app/`)
  - Bridges USB OTG serial + USB DFU 1.1 OTA flashing to the Mac Host Server over WebSocket (`/ws`) and streams live camera video over WebRTC.
  - Listens on `:8766/connect` so the host server can trigger connection automatically.
- **Mac Host Server** (`server/host_server.py`) + **Remote Control Web UI** (`server/static/index.html`)
  - Serves the mobile- and desktop-friendly remote control dashboard at `http://localhost:8765/` (also reachable from a phone over Tailscale on port `8765`).
  - **Live Camera:** WebRTC viewer (`/api/webrtc/viewer`) with automatic/manual MJPEG stream fallback (`/api/stream.mjpeg`) and snapshot endpoint (`/api/frame.jpg`).
  - **Remote Drive Controls:** Keyboard (`Arrow` keys / `WASD`, `Space`/`Esc` to stop) and touch-safe Pointer D-pad (`▲`, `◀`, `■ STOP`, `▶`, `▼`), plus `POST /api/drive` and `POST /api/stop`. Disconnecting the active driving browser tab sends an automatic `STOP`.
  - **Tunable Polling Interval:** Defaults to **`0.25 s` (`250 ms`)**, adjustable live in the Web UI (`0.05 s`–`5.00 s` via slider, numeric input, or presets) with synchronized Arduino watchdog TTL.
  - **Calibration & Vision:** Drive/turn speed sliders, motor swap/invert toggles (saved in `localStorage`), and optional OpenCV face detection toggle (`POST /api/vision`, disabled by default on this branch for low-latency driving).

## Quick Start

1. Wire **M1** and **M2** motors to the **HW-130** shield mounted on the **Arduino UNO R4 Minima** and plug it into the **Pixel 4a** via USB-C OTG (with Tailscale running on both devices).
2. Open **Arduino OTG Hub** on the Pixel 4a.
3. On your Mac, run:
   ```bash
   ./start.sh
   ```
   This starts `server/host_server.py`, triggers the Pixel 4a webhook (`:8766/connect`), and opens `http://localhost:8765/` in your browser (or open `http://<mac-tailscale-host>:8765/` from a second phone).

## Updating Arduino Firmware

- **From the Web Dashboard (`http://localhost:8765/`):** Expand **Engineering Tools, Serial Console & OTA Firmware**, set version (e.g. `2.0.0`), and click **Compile & Flash UNO R4**.
- **Direct USB via `arduino-cli`:**
  ```bash
  arduino-cli compile --fqbn arduino:renesas_uno:minima arduino-firmware/nano_controller
  arduino-cli upload --fqbn arduino:renesas_uno:minima -p /dev/cu.usbmodem* arduino-firmware/nano_controller
  ```
- **From the CLI over Wireless ADB:**
  ```bash
  ./scripts/push_revision.sh 2.0.0 500 false
  ```
- **Recovery Mode (UNO R4 Minima):** Double-tap the physical **RESET** button on the board to force it into `Santiago DFU` (`0x2341:0x0369`) bootloader mode.

## Project Layout

```text
├── start.sh                              # One-command server + browser + webhook launcher
├── server/
│   ├── host_server.py                    # aiohttp + aiortc WebSocket/WebRTC/Drive/OTA server (:8765)
│   ├── vision.py                         # OpenCV vision pipeline (toggleable via /api/vision)
│   ├── static/
│   │   └── index.html                    # Camera + Arrow/Touch D-Pad + 0.25s tunable polling UI
│   └── .venv/                            # Python 3.12 uv environment
├── arduino-firmware/
│   └── nano_controller/nano_controller.ino # UNO R4 + HW-130 74HC595 motor & telemetry firmware
├── android-app/                          # Jetpack Compose Android OTG + WebRTC + DFU app
├── scripts/
│   └── push_revision.sh                  # Compile & push firmware over ADB
└── flake.nix                             # Optional Nix devShell definition
```
