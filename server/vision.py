"""
Gesture-recognition vision pipeline for the Robot Hardware Host Hub.

Drop-in replacement for server/vision.py: same VisionProcessor class and the same
process(img_rgb) -> (annotated_rgb, serial_cmd_or_none) contract, so host_server.py
does not change.

Needs:  pip install "mediapipe==0.10.21"   (bundled hand model, no extra download)

Gestures -> Arduino commands (edit GESTURE_COMMANDS to change the mapping):
    OPEN_PALM  -> LED ON
    FIST       -> LED OFF
    PEACE      -> BLINK 250   (fast blink)
    POINT      -> BLINK 1000  (slow blink)
    THUMBS_UP  -> BLINK 100   (very fast blink)
"""

from typing import Optional, Sequence, Tuple
import cv2
import numpy as np

try:
    import mediapipe as mp
except ImportError:  # keeps the server alive (no gestures) if mediapipe is missing
    mp = None

GESTURE_COMMANDS = {
    "OPEN_PALM": "LED ON",
    "FIST": "LED OFF",
    "PEACE": "BLINK 250",
    "POINT": "BLINK 1000",
    "THUMBS_UP": "BLINK 100",
}

STABLE_FRAMES = 5   # same gesture this many frames in a row before a command is sent
LOST_FRAMES = 15    # frames without a hand before the gesture resets to "none"

# MediaPipe hand landmark indices
WRIST = 0
THUMB_TIP, THUMB_IP, THUMB_MCP = 4, 3, 2
FINGERS = {  # name: (tip, pip, mcp)
    "index": (8, 6, 5),
    "middle": (12, 10, 9),
    "ring": (16, 14, 13),
    "pinky": (20, 18, 17),
}

Point = Tuple[float, float]


def _dist(a: Point, b: Point) -> float:
    return float(np.hypot(a[0] - b[0], a[1] - b[1]))


def classify_gesture(lm: Sequence[Point]) -> Optional[str]:
    """lm: 21 (x, y) landmarks in image coords (y grows downward). Returns a gesture name or None."""
    wrist = lm[WRIST]
    # A finger counts as extended when its tip is farther from the wrist than its middle joint.
    # Using distance (not 'tip above pip') keeps it working when the hand is rotated.
    ext = {n: _dist(lm[t], wrist) > _dist(lm[p], wrist) * 1.05 for n, (t, p, _) in FINGERS.items()}
    n_ext = sum(ext.values())

    # Thumb is extended when its tip is clearly away from the index-finger base.
    palm = _dist(lm[WRIST], lm[9]) or 1.0
    thumb_out = _dist(lm[THUMB_TIP], lm[5]) > 0.6 * palm
    # Thumbs-up: thumb out and clearly higher on screen than the wrist, other fingers curled.
    thumb_up = thumb_out and lm[THUMB_TIP][1] < lm[THUMB_MCP][1] - 0.4 * palm

    if n_ext == 0:
        return "THUMBS_UP" if thumb_up else "FIST"
    if n_ext == 4:
        return "OPEN_PALM"
    if ext["index"] and ext["middle"] and not ext["ring"] and not ext["pinky"]:
        return "PEACE"
    if ext["index"] and n_ext == 1:
        return "POINT"
    return None


class VisionProcessor:
    def __init__(self) -> None:
        self.hands = None
        if mp is not None:
            self.hands = mp.solutions.hands.Hands(
                static_image_mode=False,
                max_num_hands=1,
                model_complexity=0,          # fastest model, fine for a phone camera
                min_detection_confidence=0.6,
                min_tracking_confidence=0.5,
            )
        self._draw = mp.solutions.drawing_utils if mp else None
        self._conn = mp.solutions.hands.HAND_CONNECTIONS if mp else None

        self.current: Optional[str] = None     # last gesture that triggered a command
        self._candidate: Optional[str] = None
        self._streak = 0
        self._lost = 0
        self.last_cmd: Optional[str] = None

    def process(self, img_rgb: np.ndarray) -> Tuple[np.ndarray, Optional[str]]:
        out = img_rgb.copy()
        cmd: Optional[str] = None
        gesture: Optional[str] = None

        if self.hands is None:
            cv2.putText(out, "mediapipe not installed", (12, 26),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 80, 80), 2)
            return out, None

        res = self.hands.process(img_rgb)
        if res.multi_hand_landmarks:
            hand = res.multi_hand_landmarks[0]
            self._draw.draw_landmarks(out, hand, self._conn)
            h, w = img_rgb.shape[:2]
            pts = [(p.x * w, p.y * h) for p in hand.landmark]
            gesture = classify_gesture(pts)
            self._lost = 0
        else:
            self._lost += 1
            if self._lost >= LOST_FRAMES:
                self.current = None
                self._candidate, self._streak = None, 0

        # Debounce: only act when the same gesture is seen STABLE_FRAMES times in a row.
        if gesture is not None:
            if gesture == self._candidate:
                self._streak += 1
            else:
                self._candidate, self._streak = gesture, 1
            if self._streak >= STABLE_FRAMES and gesture != self.current:
                self.current = gesture
                cmd = GESTURE_COMMANDS.get(gesture)
                if cmd:
                    self.last_cmd = cmd

        label = f"Gesture: {gesture or '-'}   Sent: {self.last_cmd or '-'}"
        cv2.putText(out, label, (12, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 230, 118), 2)
        return out, cmd
