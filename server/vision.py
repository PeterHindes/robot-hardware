"""
Gesture-recognition vision pipeline for the Robot Hardware Host Hub.

Drop-in replacement for server/vision.py: same VisionProcessor class and the same
process(img_rgb) -> (annotated_rgb, serial_cmd_or_none) contract, so host_server.py
does not change.

Needs:  pip install "mediapipe==0.10.21"   (bundled hand model, no extra download)
"""

import logging
from pathlib import Path
from typing import Optional, Sequence, Tuple

import cv2
import numpy as np

try:
    import joblib
except ImportError:
    joblib = None

try:
    import mediapipe as mp
except ImportError:  # keeps the server alive (no gestures) if mediapipe is missing
    mp = None

log = logging.getLogger("vision")

GESTURE_COMMANDS = {
    "palm": "LED ON",
    "fist": "LED OFF",
    "peace": "BLINK 250",
    "one": "BLINK 1000",
    "like": "BLINK 100",
    "dislike": "BLINK 2000",
    "ok": "LED TOGGLE",
    "rock": None,
    "call": "PING",
    "mute": "STREAM OFF",
    "no_gesture": None,
}

DRIVE_COMMANDS = {
    "palm": "FWD",
    "fist": "STOP",
    "peace": "RIGHT",
    "one": "LEFT",
    "like": None,
    "dislike": "BACK",
    "ok": None,
    "rock": None,
    "call": None,
    "mute": None,
    "no_gesture": None,
}

MODE_SWITCH_GESTURE = "rock"

MODEL_PATH = Path(__file__).resolve().parent / "gesture_model.joblib"
CONFIDENCE_THRESHOLD = 0.85
STABLE_FRAMES = 5   # same gesture this many frames in a row before a command is sent
LOST_FRAMES = 15    # frames without a hand before the gesture resets to "none"

# MediaPipe hand landmark indices
WRIST = 0
THUMB_TIP, THUMB_IP, THUMB_MCP = 4, 3, 2
INDEX_MCP, MIDDLE_MCP, PINKY_MCP = 5, 9, 17
FINGERS = {  # name: (tip, pip, mcp)
    "index": (8, 6, 5),
    "middle": (12, 10, 9),
    "ring": (16, 14, 13),
    "pinky": (20, 18, 17),
}

Point = Tuple[float, float]


def _dist(a: Point, b: Point) -> float:
    return float(np.hypot(a[0] - b[0], a[1] - b[1]))


def landmarks_to_features(landmarks: Sequence[Sequence[float]]) -> Optional[np.ndarray]:
    """Convert 21 (x, y) landmarks into a 42-D wrist-centered, palm-scaled feature vector.

    - Translates so the wrist (index 0) is at (0, 0).
    - Scales by palm size (distance from wrist to middle-finger MCP, index 9).
    - Does NOT rotate-normalize so orientation-dependent gestures (like vs dislike) stay distinct.
    - Mirrors left/flipped chirality across the vertical axis so both hands map consistently.
    """
    if len(landmarks) != 21:
        return None
    pts = np.asarray(landmarks, dtype=np.float32)[:, :2].copy()
    if not np.all(np.isfinite(pts)):
        return None

    pts -= pts[WRIST]
    palm_size = float(np.linalg.norm(pts[MIDDLE_MCP]))
    if palm_size < 1e-6:
        return None
    pts /= palm_size

    # Canonicalize 2D chirality without rotating: keep wrist->index vs wrist->pinky cross >= 0.
    cross = float(pts[INDEX_MCP, 0] * pts[PINKY_MCP, 1] - pts[INDEX_MCP, 1] * pts[PINKY_MCP, 0])
    if cross < 0.0:
        pts[:, 0] = -pts[:, 0]

    return pts.reshape(-1)


def classify_gesture(lm: Sequence[Point]) -> Optional[str]:
    """Fallback rule-based classifier for 21 (x, y) landmarks in image coordinates."""
    wrist = lm[WRIST]
    ext = {n: _dist(lm[t], wrist) > _dist(lm[p], wrist) * 1.05 for n, (t, p, _) in FINGERS.items()}
    n_ext = sum(ext.values())

    palm = _dist(lm[WRIST], lm[MIDDLE_MCP]) or 1.0
    thumb_out = _dist(lm[THUMB_TIP], lm[INDEX_MCP]) > 0.6 * palm
    thumb_up = thumb_out and lm[THUMB_TIP][1] < lm[THUMB_MCP][1] - 0.4 * palm

    if n_ext == 0:
        return "like" if thumb_up else "fist"
    if n_ext == 4:
        return "palm"
    if ext["index"] and ext["middle"] and not ext["ring"] and not ext["pinky"]:
        return "peace"
    if ext["index"] and n_ext == 1:
        return "one"
    return "no_gesture"


class VisionProcessor:
    def __init__(
        self,
        model_path: Path = MODEL_PATH,
        confidence_threshold: float = CONFIDENCE_THRESHOLD,
    ) -> None:
        self.confidence_threshold = confidence_threshold
        self.hands = None
        if mp is not None:
            self.hands = mp.solutions.hands.Hands(
                static_image_mode=False,
                max_num_hands=2,
                model_complexity=0,
                min_detection_confidence=0.7,
                min_tracking_confidence=0.6,
            )
        self._draw = mp.solutions.drawing_utils if mp else None
        self._conn = mp.solutions.hands.HAND_CONNECTIONS if mp else None

        self.model = None
        self.classes: list[str] = []
        self._load_model(Path(model_path))

        self.face_detect_enabled: bool = True  # compatibility flag for host_server.py
        self.mode: str = "EMOTION"             # "EMOTION" or "DRIVE" (toggled by MODE_SWITCH_GESTURE)
        self.current: Optional[str] = None     # last gesture that completed debounce
        self._candidate: Optional[str] = None
        self._streak = 0
        self._lost = 0
        self.last_cmd: Optional[str] = None
        self.last_gesture: Optional[str] = None
        self.last_confidence: float = 0.0

    def _load_model(self, model_path: Path) -> None:
        if joblib is None or not model_path.is_file():
            log.warning("Gesture model %s not found; using rule-based fallback.", model_path)
            return
        try:
            bundle = joblib.load(model_path)
            if isinstance(bundle, dict) and "model" in bundle:
                self.model = bundle["model"]
                self.classes = list(bundle.get("classes", []))
            else:
                self.model = bundle
                self.classes = list(getattr(bundle, "classes_", []))
            log.info("Loaded gesture model from %s (%d classes).", model_path, len(self.classes))
        except Exception as exc:
            log.warning("Failed to load %s (%s); using rule-based fallback.", model_path, exc)
            self.model = None
            self.classes = []

    def _passes_geometry_guard(self, label: str, feats: np.ndarray) -> bool:
        """Reject obvious false positives (e.g. curved 'zero' hand predicted as 'mute'/'one')."""
        if label not in ("one", "mute"):
            return True
        pts = feats.reshape(21, 2)
        index_tip_dist = float(np.linalg.norm(pts[8]))
        index_pip_dist = float(np.linalg.norm(pts[6]))
        return index_tip_dist > index_pip_dist * 1.10

    def _is_closed_fist(self, feats: np.ndarray) -> bool:
        """Return True when all four fingers are curled and the thumb is tucked in (works from side angles)."""
        pts = feats.reshape(21, 2)
        for tip_idx, pip_idx in ((8, 6), (12, 10), (16, 14), (20, 18)):
            if float(np.linalg.norm(pts[tip_idx])) > float(np.linalg.norm(pts[pip_idx])) * 1.02:
                return False
        d_thumb_index = float(np.linalg.norm(pts[4] - pts[6]))
        d_thumb_middle = float(np.linalg.norm(pts[4] - pts[10]))
        return min(d_thumb_index, d_thumb_middle) < 0.65

    def _is_open_palm(self, feats: np.ndarray) -> bool:
        """Return True when all four non-thumb fingers are extended (works even if thumb is tucked)."""
        pts = feats.reshape(21, 2)
        for tip_idx, pip_idx in ((8, 6), (12, 10), (16, 14), (20, 18)):
            if float(np.linalg.norm(pts[tip_idx])) <= float(np.linalg.norm(pts[pip_idx])) * 1.15:
                return False
        return True

    def _predict_ml(self, landmarks: Sequence[Sequence[float]]) -> Tuple[str, float]:
        feats = landmarks_to_features(landmarks)
        if feats is None:
            return "no_gesture", 0.0
        x = feats.reshape(1, -1)
        if hasattr(self.model, "predict_proba"):
            probs = self.model.predict_proba(x)[0]
            best_idx = int(np.argmax(probs))
            conf = float(probs[best_idx])
            label = self.classes[best_idx] if self.classes else str(self.model.classes_[best_idx])
        else:
            pred = self.model.predict(x)[0]
            label = self.classes[int(pred)] if isinstance(pred, (int, np.integer)) and self.classes else str(pred)
            conf = 1.0

        # Open-palm fallback: all 4 fingers extended -> palm even if thumb is tucked (when uncertain)
        if self._is_open_palm(feats) and ((label == "palm" and conf >= 0.40) or conf < self.confidence_threshold):
            if label not in ("ok", "peace", "rock") or conf < self.confidence_threshold:
                return "palm", max(conf, self.confidence_threshold)

        # Side-angle fist fallback: no fingers sticking out & thumb tucked -> fist
        if self._is_closed_fist(feats) and (
            (label == "fist" and conf >= 0.40) or label == "no_gesture" or conf < self.confidence_threshold
        ):
            if label not in ("like", "dislike", "call", "ok"):
                return "fist", max(conf, self.confidence_threshold)

        if conf < self.confidence_threshold or not self._passes_geometry_guard(label, feats):
            return "no_gesture", conf
        return label, conf

    def process(self, img_rgb: np.ndarray) -> Tuple[np.ndarray, Optional[str]]:
        if not self.face_detect_enabled:
            return img_rgb, None
        out = img_rgb.copy()
        cmd: Optional[str] = None
        gesture: Optional[str] = None
        conf: float = 0.0

        if self.hands is None:
            cv2.putText(out, "mediapipe not installed", (12, 26),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 80, 80), 2)
            self.last_gesture = None
            self.last_confidence = 0.0
            return out, None

        res = self.hands.process(img_rgb)
        if res.multi_hand_landmarks:
            best_hand = res.multi_hand_landmarks[0]
            best_gesture: Optional[str] = None
            best_conf: float = -1.0

            if self.model is not None:
                # If 2 hands are visible (e.g. one holding a phone), prefer an active non-no_gesture hand.
                for candidate in res.multi_hand_landmarks:
                    norm_pts = [(p.x, p.y) for p in candidate.landmark]
                    g, c = self._predict_ml(norm_pts)
                    score = (1.0 if g != "no_gesture" else 0.0) + c
                    if score > best_conf:
                        best_conf = score
                        best_hand = candidate
                        best_gesture = g
                        conf = c
                gesture = best_gesture
            else:
                h, w = img_rgb.shape[:2]
                pts = [(p.x * w, p.y * h) for p in best_hand.landmark]
                gesture = classify_gesture(pts)
                conf = 1.0 if gesture and gesture != "no_gesture" else 0.0

            self._draw.draw_landmarks(out, best_hand, self._conn)
            self._lost = 0
        else:
            self._lost += 1
            if self._lost >= LOST_FRAMES:
                self.current = None
                self._candidate, self._streak = None, 0

        self.last_gesture = gesture
        self.last_confidence = conf

        # Debounce: only act when the same gesture is seen STABLE_FRAMES times in a row.
        if gesture is not None:
            if gesture == self._candidate:
                self._streak += 1
            else:
                self._candidate, self._streak = gesture, 1
            if self._streak >= STABLE_FRAMES and gesture != self.current:
                self.current = gesture
                if gesture == MODE_SWITCH_GESTURE:
                    self.mode = "DRIVE" if self.mode == "EMOTION" else "EMOTION"
                    cmd = f"MODE {self.mode}"
                else:
                    cmd_map = DRIVE_COMMANDS if self.mode == "DRIVE" else GESTURE_COMMANDS
                    cmd = cmd_map.get(gesture)
                if cmd:
                    self.last_cmd = cmd

        conf_txt = f" ({conf:.2f})" if gesture is not None else ""
        engine_txt = "ML" if self.model is not None else "Rule"
        label = f"[{self.mode}|{engine_txt}] Gesture: {gesture or '-'}{conf_txt}   Cmd: {self.last_cmd or '-'}"
        color = (255, 165, 0) if self.mode == "DRIVE" else (0, 230, 118)
        cv2.putText(out, label, (12, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.62, color, 2)
        return out, cmd
