"""Extract normalized 21-landmark feature arrays from HaGRIDv2 JSON annotations.

Verifies that train and val user_ids are strictly disjoint before saving compressed
NumPy datasets (features.npz) for train.py and evaluate.py.
"""

from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import sys

import numpy as np

TRAINING_DIR = Path(__file__).resolve().parent
SERVER_DIR = TRAINING_DIR.parent
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from vision import landmarks_to_features  # noqa: E402

CLASSES = (
    "palm",
    "fist",
    "peace",
    "one",
    "like",
    "dislike",
    "ok",
    "rock",
    "call",
    "mute",
    "no_gesture",
)
CLASS_TO_IDX = {name: idx for idx, name in enumerate(CLASSES)}
DEFAULT_DATA_DIR = TRAINING_DIR / "data"


def resolve_annotations_root(data_dir: Path) -> Path:
    nested = data_dir / "annotations" / "annotations"
    if (nested / "train").is_dir():
        return nested
    direct = data_dir / "annotations"
    if (direct / "train").is_dir():
        return direct
    raise FileNotFoundError(
        f"Could not find train/ annotation folder under {data_dir}. Run download_data.py first."
    )


def load_split(split_dir: Path) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    features: list[np.ndarray] = []
    labels: list[int] = []
    user_ids: list[str] = []
    skipped = Counter()

    json_files = sorted(split_dir.glob("*.json"))
    if not json_files:
        raise FileNotFoundError(f"No JSON files found in {split_dir}")

    for json_path in json_files:
        data = json.loads(json_path.read_text(encoding="utf-8"))
        for item in data.values():
            uid = str(item.get("user_id") or "")
            item_labels = item.get("labels") or []
            item_lms = item.get("hand_landmarks") or []
            for lbl, lm in zip(item_labels, item_lms):
                if lbl not in CLASS_TO_IDX:
                    skipped["other_class"] += 1
                    continue
                if not lm or len(lm) != 21:
                    skipped["bad_landmarks"] += 1
                    continue
                vec = landmarks_to_features(lm)
                if vec is None:
                    skipped["degenerate_palm"] += 1
                    continue
                features.append(vec)
                labels.append(CLASS_TO_IDX[lbl])
                user_ids.append(uid)

    X = np.vstack(features).astype(np.float32)
    y = np.asarray(labels, dtype=np.int64)
    users = np.asarray(user_ids)
    if skipped:
        print(f"  Skipped in {split_dir.name}: {dict(skipped)}")
    return X, y, users


def cap_per_class_by_user(
    X: np.ndarray,
    y: np.ndarray,
    users: np.ndarray,
    max_per_class: int,
    seed: int = 42,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    if max_per_class <= 0:
        return X, y, users
    rng = np.random.default_rng(seed)
    keep_indices: list[np.ndarray] = []
    for cls_idx in range(len(CLASSES)):
        cls_mask = y == cls_idx
        cls_indices = np.flatnonzero(cls_mask)
        if len(cls_indices) <= max_per_class:
            keep_indices.append(cls_indices)
            continue
        # Sample whole user groups so no user is partially split/overrepresented.
        cls_users = np.unique(users[cls_indices])
        rng.shuffle(cls_users)
        chosen: list[np.ndarray] = []
        total = 0
        user_to_idx: dict[str, list[int]] = {}
        for idx in cls_indices:
            user_to_idx.setdefault(str(users[idx]), []).append(int(idx))
        for u in cls_users:
            u_idx = user_to_idx[str(u)]
            chosen.append(np.asarray(u_idx, dtype=np.int64))
            total += len(u_idx)
            if total >= max_per_class:
                break
        merged = np.concatenate(chosen)[:max_per_class]
        keep_indices.append(merged)
    all_keep = np.sort(np.concatenate(keep_indices))
    return X[all_keep], y[all_keep], users[all_keep]


def print_summary(name: str, y: np.ndarray, users: np.ndarray) -> None:
    counts = Counter(int(v) for v in y)
    print(f"\n{name}: {len(y)} samples, {len(np.unique(users))} unique users")
    for idx, cls_name in enumerate(CLASSES):
        print(f"  {cls_name:12s}: {counts.get(idx, 0):6d}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract normalized hand landmark features from HaGRIDv2 JSONs.")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR, help="Directory containing annotations/")
    parser.add_argument("--out-file", type=Path, default=DEFAULT_DATA_DIR / "features.npz", help="Output .npz path")
    parser.add_argument("--max-train-per-class", type=int, default=0, help="Optional cap per class in train (0 = all)")
    parser.add_argument("--max-val-per-class", type=int, default=0, help="Optional cap per class in val (0 = all)")
    args = parser.parse_args()

    ann_root = resolve_annotations_root(args.data_dir)
    print(f"Reading annotations from {ann_root}")

    X_train, y_train, u_train = load_split(ann_root / "train")
    X_val, y_val, u_val = load_split(ann_root / "val")

    overlap = set(u_train.tolist()) & set(u_val.tolist())
    if overlap:
        print(f"WARNING: Found {len(overlap)} overlapping user_ids between train and val; removing them from val.")
        keep = ~np.isin(u_val, list(overlap))
        X_val, y_val, u_val = X_val[keep], y_val[keep], u_val[keep]
    else:
        print("Verified train/val user_id split: 0 overlapping users.")

    if args.max_train_per_class > 0:
        X_train, y_train, u_train = cap_per_class_by_user(X_train, y_train, u_train, args.max_train_per_class)
    if args.max_val_per_class > 0:
        X_val, y_val, u_val = cap_per_class_by_user(X_val, y_val, u_val, args.max_val_per_class)

    print_summary("Train", y_train, u_train)
    print_summary("Val", y_val, u_val)

    args.out_file.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        args.out_file,
        X_train=X_train,
        y_train=y_train,
        X_val=X_val,
        y_val=y_val,
        classes=np.asarray(CLASSES),
    )
    size_mb = args.out_file.stat().st_size / (1024 * 1024)
    print(f"\nSaved {args.out_file} ({size_mb:.2f} MB)")


if __name__ == "__main__":
    main()
