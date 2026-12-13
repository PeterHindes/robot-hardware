"""MoodBot expressive face renderer and offline voice feedback (pyttsx3).

Works standalone with OpenCV on any Windows laptop or alongside live_demo.py.
"""

from __future__ import annotations

import queue
import threading
import time
from typing import Dict, Optional, Tuple

import cv2
import numpy as np

try:
    import pythoncom
    import win32com.client
except ImportError:
    pythoncom = None
    win32com = None

try:
    import pyttsx3
except ImportError:
    pyttsx3 = None


# (gesture, mode) or serial_cmd -> (expression_name, spoken_line)
COMMAND_REACTIONS: Dict[str, Tuple[str, str]] = {
    # EMOTION mode commands
    "LED ON": ("awake", "Hey there! I am awake and ready."),
    "LED OFF": ("sleep", "Okay, resting now. Wake me anytime."),
    "BLINK 100": ("happy", "Nice job! You look energized, keep going!"),
    "BLINK 2000": ("supportive", "Tough moment? Take a deep breath, you have got this."),
    "BLINK 250": ("chill", "Peaceful vibes. Time for a quick breather."),
    "BLINK 1000": ("focused", "Focus mode on. One step at a time."),
    "LED TOGGLE": ("wink", "Glad you are doing okay!"),
    "PING": ("curious", "Want to chat? I am right here with you."),
    "STREAM OFF": ("quiet", "Quiet study mode. I will stay out of your way."),
    # Mode switches
    "MODE DRIVE": ("excited", "Drive mode active! Ready to move."),
    "MODE EMOTION": ("awake", "Emotion mode active! Checking in with you."),
    # DRIVE mode commands
    "FWD": ("drive_fwd", "Moving forward."),
    "BACK": ("drive_back", "Moving backward."),
    "LEFT": ("drive_left", "Turning left."),
    "RIGHT": ("drive_right", "Turning right."),
    "STOP": ("stop", "Stopping."),
}

# BGR colors per expression
_FACE_BG = (28, 24, 20)
_ACCENT_COLORS: Dict[str, Tuple[int, int, int]] = {
    "awake": (130, 235, 110),
    "happy": (90, 230, 255),
    "supportive": (255, 190, 110),
    "chill": (200, 220, 120),
    "focused": (255, 200, 80),
    "wink": (160, 240, 160),
    "curious": (255, 170, 220),
    "quiet": (180, 180, 190),
    "sleep": (160, 140, 120),
    "excited": (80, 180, 255),
    "drive_fwd": (80, 180, 255),
    "drive_back": (80, 150, 255),
    "drive_left": (80, 200, 255),
    "drive_right": (80, 200, 255),
    "stop": (90, 110, 255),
}


class VoiceSpeaker:
    """Non-blocking offline TTS speaker using Windows SAPI5 (or pyttsx3 fallback)."""

    def __init__(self, enabled: bool = True, rate: int = 170) -> None:
        has_backend = (win32com is not None) or (pyttsx3 is not None)
        self.enabled = enabled and has_backend
        self.rate = rate
        self._queue: queue.Queue[Optional[str]] = queue.Queue(maxsize=2)
        self._thread: Optional[threading.Thread] = None
        if self.enabled:
            self._thread = threading.Thread(target=self._worker, daemon=True)
            self._thread.start()

    def _worker(self) -> None:
        if pythoncom is not None:
            pythoncom.CoInitialize()
        sapi = None
        engine = None
        try:
            if win32com is not None:
                sapi = win32com.client.Dispatch("SAPI.SpVoice")
                # Map wpm (~170) to SAPI Rate (-10..10, 0 is normal ~180 wpm)
                sapi.Rate = max(-10, min(10, int(round((self.rate - 170) / 15))))
            elif pyttsx3 is not None:
                engine = pyttsx3.init()
                engine.setProperty("rate", self.rate)

            while True:
                text = self._queue.get()
                if text is None:
                    break
                try:
                    if sapi is not None:
                        sapi.Speak(text)
                    elif engine is not None:
                        engine.say(text)
                        engine.runAndWait()
                except Exception:
                    pass
        except Exception:
            self.enabled = False
        finally:
            if engine is not None:
                try:
                    engine.stop()
                except Exception:
                    pass
            if pythoncom is not None:
                pythoncom.CoUninitialize()

    def speak(self, text: str) -> None:
        if not self.enabled or not text:
            return
        # Drop older queued lines so speech stays responsive to the latest gesture.
        while not self._queue.empty():
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break
        try:
            self._queue.put_nowait(text)
        except queue.Full:
            pass

    def close(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            try:
                self._queue.put_nowait(None)
            except queue.Full:
                pass


def _wrap_text(text: str, max_chars: int = 38) -> list[str]:
    words = text.split()
    lines: list[str] = []
    cur = ""
    for w in words:
        if len(cur) + len(w) + (1 if cur else 0) <= max_chars:
            cur = f"{cur} {w}".strip()
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines[:2]


def render_face(
    expression: str = "awake",
    mode: str = "EMOTION",
    subtitle: str = "Show a hand gesture to check in!",
    now: Optional[float] = None,
    size: Tuple[int, int] = (520, 460),
) -> np.ndarray:
    """Render an expressive MoodBot face frame (BGR uint8) for OpenCV display."""
    w, h = size
    canvas = np.full((h, w, 3), _FACE_BG, dtype=np.uint8)
    t = time.monotonic() if now is None else now
    color = _ACCENT_COLORS.get(expression, (130, 235, 110))

    # Rounded visor frame
    cv2.rectangle(canvas, (18, 18), (w - 18, h - 18), (55, 50, 45), 2)

    # Mode badge
    badge_color = (0, 165, 255) if mode == "DRIVE" else (110, 220, 110)
    cv2.putText(canvas, f"MOODBOT  [{mode}]", (32, 48), cv2.FONT_HERSHEY_SIMPLEX, 0.65, badge_color, 2)
    cv2.putText(canvas, expression.upper(), (w - 175, 48), cv2.FONT_HERSHEY_SIMPLEX, 0.55, color, 2)

    cx, cy = w // 2, h // 2 - 20
    lx, rx = cx - 85, cx + 85
    ey = cy - 28

    # Periodic natural blink (every ~3.5s)
    blink_phase = t % 3.6
    is_blinking = 3.42 <= blink_phase <= 3.56

    # Directional pupil offset for DRIVE expressions
    px, py = 0, 0
    if expression == "drive_left":
        px = -18
    elif expression == "drive_right":
        px = 18
    elif expression == "drive_fwd":
        py = -10
    elif expression == "drive_back":
        py = 12

    # Draw eyes
    if expression == "sleep" or is_blinking:
        for ex in (lx, rx):
            cv2.ellipse(canvas, (ex, ey), (34, 10), 0, 0, 180, color, 4)
        if expression == "sleep":
            float_y = int(6 * np.sin(t * 2.0))
            cv2.putText(canvas, "Zzz", (rx + 42, ey - 28 + float_y), cv2.FONT_HERSHEY_SIMPLEX, 0.75, color, 2)
    elif expression == "chill":
        # Happy curved ^ ^ eyes
        for ex in (lx, rx):
            cv2.ellipse(canvas, (ex, ey + 8), (30, 18), 0, 195, 345, color, 4)
    elif expression == "wink":
        cv2.circle(canvas, (lx, ey), 30, color, 4)
        cv2.circle(canvas, (lx, ey), 11, color, -1)
        cv2.ellipse(canvas, (rx, ey + 6), (28, 14), 0, 195, 345, color, 4)
    else:
        eye_r = 34 if expression in ("happy", "excited", "awake") else 30
        for ex in (lx, rx):
            cv2.circle(canvas, (ex, ey), eye_r, color, 4)
            cv2.circle(canvas, (ex + px, ey + py), 12, color, -1)
            cv2.circle(canvas, (ex + px - 4, ey + py - 5), 4, (255, 255, 255), -1)

    # Eyebrows for supportive / curious / focused
    if expression == "supportive":
        cv2.line(canvas, (lx - 30, ey - 40), (lx + 24, ey - 50), color, 3)
        cv2.line(canvas, (rx - 24, ey - 50), (rx + 30, ey - 40), color, 3)
    elif expression == "curious":
        cv2.line(canvas, (lx - 26, ey - 44), (lx + 26, ey - 44), color, 3)
        cv2.line(canvas, (rx - 26, ey - 54), (rx + 26, ey - 48), color, 3)

    # Rosy cheeks for happy/chill
    if expression in ("happy", "chill", "excited"):
        cv2.circle(canvas, (lx - 42, ey + 42), 12, (110, 110, 230), -1)
        cv2.circle(canvas, (rx + 42, ey + 42), 12, (110, 110, 230), -1)

    # Mouth
    my = cy + 48
    if expression in ("happy", "excited"):
        cv2.ellipse(canvas, (cx, my - 6), (50, 32), 0, 10, 170, color, 4)
    elif expression in ("awake", "wink", "chill", "drive_fwd", "drive_left", "drive_right"):
        cv2.ellipse(canvas, (cx, my - 4), (42, 22), 0, 15, 165, color, 4)
    elif expression == "supportive":
        cv2.ellipse(canvas, (cx, my + 8), (32, 12), 0, 195, 345, color, 4)
    elif expression == "curious":
        cv2.circle(canvas, (cx, my + 4), 12, color, 4)
    elif expression in ("quiet", "sleep", "focused", "stop", "drive_back"):
        cv2.line(canvas, (cx - 32, my + 4), (cx + 32, my + 4), color, 4)

    # Subtitle speech bar
    cv2.rectangle(canvas, (30, h - 88), (w - 30, h - 28), (42, 38, 34), -1)
    cv2.rectangle(canvas, (30, h - 88), (w - 30, h - 28), (80, 75, 70), 1)
    lines = _wrap_text(subtitle, max_chars=40)
    for idx, line in enumerate(lines):
        cv2.putText(
            canvas,
            line,
            (44, h - 62 + idx * 24),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (240, 240, 240),
            1,
        )

    return canvas


class MoodBotCompanion:
    """Coordinates MoodBot's animated face state and offline voice feedback."""

    def __init__(self, enable_voice: bool = True) -> None:
        self.expression: str = "awake"
        self.subtitle: str = "Show a hand gesture to check in!"
        self.speaker = VoiceSpeaker(enabled=enable_voice)
        self._last_spoken_cmd: Optional[str] = None
        self._last_spoken_ts: float = 0.0

    def handle_command(self, serial_cmd: Optional[str]) -> None:
        if not serial_cmd:
            return
        expr, line = COMMAND_REACTIONS.get(serial_cmd, ("awake", f"Command: {serial_cmd}"))
        self.expression = expr
        self.subtitle = line

        now = time.monotonic()
        if serial_cmd != self._last_spoken_cmd or (now - self._last_spoken_ts) > 2.5:
            self.speaker.speak(line)
            self._last_spoken_cmd = serial_cmd
            self._last_spoken_ts = now

    def render(self, mode: str) -> np.ndarray:
        return render_face(expression=self.expression, mode=mode, subtitle=self.subtitle)

    def close(self) -> None:
        self.speaker.close()
