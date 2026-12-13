"""Train and compare scikit-learn gesture classifiers on extracted landmark features."""

from __future__ import annotations

import argparse
from pathlib import Path
import time

import joblib
import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, f1_score
from sklearn.neural_network import MLPClassifier
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

TRAINING_DIR = Path(__file__).resolve().parent
SERVER_DIR = TRAINING_DIR.parent
DEFAULT_FEATURES = TRAINING_DIR / "data" / "features.npz"
DEFAULT_MODEL_OUT = SERVER_DIR / "gesture_model.joblib"


def augment_landmarks(X: np.ndarray, y: np.ndarray, seed: int = 42) -> tuple[np.ndarray, np.ndarray]:
    """Create one mildly tilted/foreshortened copy per sample to improve side-angle robustness (e.g. fist).

    Uses small rotations (+/-25 deg) so orientation-dependent gestures (like vs dislike) never overlap.
    """
    rng = np.random.default_rng(seed)
    pts = X.reshape(-1, 21, 2).copy()
    n = len(pts)

    # Mild horizontal foreshortening (simulates turning hand slightly sideways)
    x_scale = rng.uniform(0.65, 1.0, size=(n, 1))
    pts[:, :, 0] *= x_scale

    # Mild 2D rotation (+/- 25 degrees)
    angles = rng.uniform(-np.deg2rad(25.0), np.deg2rad(25.0), size=n)
    cos_a = np.cos(angles)[:, None]
    sin_a = np.sin(angles)[:, None]
    rx = pts[:, :, 0] * cos_a - pts[:, :, 1] * sin_a
    ry = pts[:, :, 0] * sin_a + pts[:, :, 1] * cos_a
    pts[:, :, 0] = rx
    pts[:, :, 1] = ry

    # Re-normalize by palm size (wrist=0 -> middle_mcp=9) and chirality cross >= 0
    palm_sizes = np.linalg.norm(pts[:, 9, :], axis=1, keepdims=True)
    valid = palm_sizes[:, 0] > 1e-6
    pts = pts[valid] / palm_sizes[valid][:, :, None]
    y_aug = y[valid]

    cross = pts[:, 5, 0] * pts[:, 17, 1] - pts[:, 5, 1] * pts[:, 17, 0]
    flip_mask = cross < 0.0
    pts[flip_mask, :, 0] = -pts[flip_mask, :, 0]

    X_aug = pts.reshape(-1, 42).astype(np.float32)
    return np.vstack([X, X_aug]), np.concatenate([y, y_aug])


def build_candidates(seed: int = 42) -> dict[str, object]:
    return {
        "LogisticRegression": make_pipeline(
            StandardScaler(),
            LogisticRegression(max_iter=1000, alpha=0.5, random_state=seed),
        ),
        "RandomForest": RandomForestClassifier(
            n_estimators=150,
            max_depth=24,
            min_samples_leaf=2,
            n_jobs=-1,
            random_state=seed,
        ),
        "MLP": make_pipeline(
            StandardScaler(),
            MLPClassifier(
                hidden_layer_sizes=(128, 64),
                activation="relu",
                batch_size=512,
                max_iter=80,
                early_stopping=True,
                validation_fraction=0.1,
                n_iter_no_change=8,
                random_state=seed,
            ),
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Train and compare hand-gesture classifiers.")
    parser.add_argument("--features", type=Path, default=DEFAULT_FEATURES, help="Path to features.npz")
    parser.add_argument("--model-out", type=Path, default=DEFAULT_MODEL_OUT, help="Path to save best .joblib model")
    parser.add_argument("--seed", type=int, default=42, help="Random seed")
    args = parser.parse_args()

    data = np.load(args.features, allow_pickle=False)
    X_train = data["X_train"]
    y_train = data["y_train"]
    X_val = data["X_val"]
    y_val = data["y_val"]
    classes = [str(c) for c in data["classes"]]

    print(f"Loaded {args.features}: train={X_train.shape}, val={X_val.shape}, classes={len(classes)}")
    X_train, y_train = augment_landmarks(X_train, y_train, seed=args.seed)
    print(f"After tilt/yaw augmentation: train={X_train.shape}")

    candidates = build_candidates(seed=args.seed)
    results: list[tuple[str, float, float, float, object]] = []

    for name, clf in candidates.items():
        t0 = time.perf_counter()
        print(f"\nTraining {name} ...", flush=True)
        clf.fit(X_train, y_train)
        elapsed = time.perf_counter() - t0
        preds = clf.predict(X_val)
        acc = float(accuracy_score(y_val, preds))
        macro_f1 = float(f1_score(y_val, preds, average="macro"))
        print(f"  {name:20s} | val_acc={acc:.4f} | macro_f1={macro_f1:.4f} | time={elapsed:.1f}s")
        results.append((name, acc, macro_f1, elapsed, clf))

    results.sort(key=lambda r: (r[1], r[2]), reverse=True)
    best_name, best_acc, best_f1, _, best_model = results[0]

    print("\n=== Model Comparison (sorted by val accuracy) ===")
    for name, acc, macro_f1, elapsed, _ in results:
        marker = " <-- BEST" if name == best_name else ""
        print(f"  {name:20s} | val_acc={acc:.4f} | macro_f1={macro_f1:.4f} | time={elapsed:5.1f}s{marker}")

    args.model_out.parent.mkdir(parents=True, exist_ok=True)
    bundle = {
        "model": best_model,
        "classes": classes,
        "model_name": best_name,
        "val_accuracy": best_acc,
        "val_macro_f1": best_f1,
    }
    joblib.dump(bundle, args.model_out, compress=3)
    size_mb = args.model_out.stat().st_size / (1024 * 1024)
    print(f"\nSaved best model ({best_name}) to {args.model_out} ({size_mb:.2f} MB)")


if __name__ == "__main__":
    main()
