"""Evaluate the saved gesture classifier on the validation set and save a confusion matrix."""

from __future__ import annotations

import argparse
from pathlib import Path

import joblib
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix

TRAINING_DIR = Path(__file__).resolve().parent
SERVER_DIR = TRAINING_DIR.parent
DEFAULT_FEATURES = TRAINING_DIR / "data" / "features.npz"
DEFAULT_MODEL = SERVER_DIR / "gesture_model.joblib"
DEFAULT_CM_OUT = TRAINING_DIR / "confusion_matrix.png"


def plot_confusion_matrix(
    cm: np.ndarray,
    classes: list[str],
    out_path: Path,
    title: str,
) -> None:
    row_sums = cm.sum(axis=1, keepdims=True)
    cm_norm = np.divide(cm.astype(np.float64), np.maximum(row_sums, 1))

    fig, ax = plt.subplots(figsize=(10.5, 9))
    im = ax.imshow(cm_norm, interpolation="nearest", cmap="Blues", vmin=0.0, vmax=1.0)
    fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04, label="Recall (row-normalized)")

    ticks = np.arange(len(classes))
    ax.set_xticks(ticks)
    ax.set_yticks(ticks)
    ax.set_xticklabels(classes, rotation=45, ha="right")
    ax.set_yticklabels(classes)
    ax.set_xlabel("Predicted label")
    ax.set_ylabel("True label")
    ax.set_title(title)

    thresh = 0.5
    for i in range(cm.shape[0]):
        for j in range(cm.shape[1]):
            count = cm[i, j]
            pct = cm_norm[i, j] * 100.0
            text_color = "white" if cm_norm[i, j] > thresh else "black"
            ax.text(
                j,
                i,
                f"{count}\n({pct:.0f}%)",
                ha="center",
                va="center",
                color=text_color,
                fontsize=7.5,
            )

    fig.tight_layout()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=160)
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate saved gesture_model.joblib on validation features.")
    parser.add_argument("--features", type=Path, default=DEFAULT_FEATURES, help="Path to features.npz")
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL, help="Path to gesture_model.joblib")
    parser.add_argument("--cm-out", type=Path, default=DEFAULT_CM_OUT, help="Output PNG path for confusion matrix")
    parser.add_argument("--threshold", type=float, default=0.7, help="Confidence threshold to report alongside argmax")
    args = parser.parse_args()

    data = np.load(args.features, allow_pickle=False)
    X_val = data["X_val"]
    y_val = data["y_val"]

    bundle = joblib.load(args.model)
    model = bundle["model"]
    classes = list(bundle["classes"])
    model_name = bundle.get("model_name", type(model).__name__)

    y_pred = model.predict(X_val)
    acc = float(accuracy_score(y_val, y_pred))
    print(f"Model: {model_name} ({args.model})")
    print(f"Validation samples: {len(y_val)}")
    print(f"Validation accuracy (argmax): {acc:.4f} ({acc * 100:.2f}%)\n")

    print("Per-class precision / recall / F1:")
    print(classification_report(y_val, y_pred, target_names=classes, digits=4))

    cm = confusion_matrix(y_val, y_pred, labels=list(range(len(classes))))

    # Top off-diagonal confusions
    confusions: list[tuple[int, str, str, float]] = []
    for i, true_name in enumerate(classes):
        row_total = max(int(cm[i].sum()), 1)
        for j, pred_name in enumerate(classes):
            if i != j and cm[i, j] > 0:
                confusions.append((int(cm[i, j]), true_name, pred_name, cm[i, j] / row_total))
    confusions.sort(reverse=True)

    print("Top confused gesture pairs (true -> predicted):")
    for count, true_name, pred_name, rate in confusions[:12]:
        print(f"  {true_name:12s} -> {pred_name:12s}: {count:4d} ({rate * 100:5.2f}% of {true_name})")

    if hasattr(model, "predict_proba") and "no_gesture" in classes:
        probs = model.predict_proba(X_val)
        max_conf = probs.max(axis=1)
        ng_idx = classes.index("no_gesture")
        y_thresh = np.where(max_conf < args.threshold, ng_idx, y_pred)
        thresh_acc = float(accuracy_score(y_val, y_thresh))
        low_conf_frac = float(np.mean(max_conf < args.threshold))
        print(
            f"\nWith confidence threshold {args.threshold:.2f} (below -> no_gesture): "
            f"val_acc={thresh_acc:.4f} ({thresh_acc * 100:.2f}%), "
            f"fallback_to_no_gesture={low_conf_frac * 100:.2f}% of frames"
        )

    title = f"{model_name} Validation Confusion Matrix (Acc = {acc * 100:.2f}%)"
    plot_confusion_matrix(cm, classes, args.cm_out, title)
    print(f"\nSaved confusion matrix image to {args.cm_out}")


if __name__ == "__main__":
    main()
