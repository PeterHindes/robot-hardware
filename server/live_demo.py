"""Live laptop webcam demo for hand-gesture recognition (no robot hardware required).

Calls VisionProcessor.process(img_rgb) directly — the exact same pipeline used by
server/host_server.py. Press 'q' to quit.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

import cv2

SERVER_DIR = Path(__file__).resolve().parent
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from moodbot_companion import MoodBotCompanion  # noqa: E402
from vision import VisionProcessor  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Webcam gesture recognition demo using VisionProcessor.")
    parser.add_argument("--camera", type=int, default=0, help="OpenCV camera index (default: 0)")
    parser.add_argument(
        "--no-mirror",
        action="store_true",
        help="Disable horizontal flip of the webcam preview (mirrored by default)",
    )
    parser.add_argument(
        "--threshold",
        type=float,
        default=0.85,
        help="Confidence threshold below which frames count as no_gesture (default: 0.85)",
    )
    parser.add_argument("--no-face", action="store_true", help="Disable the MoodBot animated face window")
    parser.add_argument("--no-voice", action="store_true", help="Disable offline pyttsx3 voice feedback")
    args = parser.parse_args()

    processor = VisionProcessor(confidence_threshold=args.threshold)
    companion = MoodBotCompanion(enable_voice=not args.no_voice)
    mode = "ML model" if processor.model is not None else "Rule-based fallback"
    print(f"VisionProcessor initialized ({mode}). Opening camera {args.camera} ... Press 'q' to quit.")

    cap = cv2.VideoCapture(args.camera)
    if not cap.isOpened():
        raise SystemExit(f"Error: Could not open webcam at index {args.camera}.")

    window_name = "Robot Gesture Demo (press q to quit)"
    flash_cmd = ""
    flash_frames = 0
    try:
        while True:
            ok, frame_bgr = cap.read()
            if not ok:
                print("Warning: Failed to read frame from webcam.")
                break

            if not args.no_mirror:
                frame_bgr = cv2.flip(frame_bgr, 1)

            frame_rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
            annotated_rgb, serial_cmd = processor.process(frame_rgb)
            if serial_cmd:
                flash_cmd = serial_cmd
                flash_frames = 18
                companion.handle_command(serial_cmd)
                print(
                    f"[{processor.mode}] [SERIAL CMD] {serial_cmd} "
                    f"(gesture={processor.last_gesture}, conf={processor.last_confidence:.2f})"
                )

            display_bgr = cv2.cvtColor(annotated_rgb, cv2.COLOR_RGB2BGR)

            gesture_txt = processor.last_gesture or "none"
            conf_txt = f"{processor.last_confidence:.2f}"
            cmd_txt = serial_cmd or f"(last: {processor.last_cmd or 'None'})"
            h = display_bgr.shape[0]
            if flash_frames > 0:
                flash_frames -= 1
                cv2.putText(
                    display_bgr,
                    f"SENT: {flash_cmd}",
                    (12, 62),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.85,
                    (0, 215, 255),
                    2,
                )
            cv2.putText(
                display_bgr,
                f"Mode: {processor.mode}  Pred: {gesture_txt} ({conf_txt})  Serial: {cmd_txt}",
                (12, h - 38),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                (255, 255, 255),
                2,
            )
            cv2.putText(
                display_bgr,
                "Show 'rock' to toggle EMOTION/DRIVE mode | Press 'q' to quit",
                (12, h - 14),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.5,
                (200, 200, 200),
                1,
            )

            cv2.imshow(window_name, display_bgr)
            if not args.no_face:
                cv2.imshow("MoodBot Face", companion.render(mode=processor.mode))
            key = cv2.waitKey(1) & 0xFF
            if key in (ord("q"), ord("Q")):
                break
    finally:
        companion.close()
        cap.release()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
