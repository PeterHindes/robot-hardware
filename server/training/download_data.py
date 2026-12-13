"""Download HaGRIDv2 annotations (with precomputed MediaPipe landmarks) to disk."""

from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import sys
import time
import urllib.error
import urllib.request
import zipfile

ANNOTATIONS_URL = (
    "https://rndml-team-cv.obs.ru-moscow-1.hc.sbercloud.ru/"
    "datasets/hagrid_v2/annotations_with_landmarks/annotations.zip"
)

TARGET_CLASSES = (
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

DEFAULT_DATA_DIR = Path(__file__).resolve().parent / "data"


def download_annotations(data_dir: Path, force: bool = False, max_retries: int = 30) -> Path:
    data_dir.mkdir(parents=True, exist_ok=True)
    zip_path = data_dir / "annotations.zip"
    tmp_path = data_dir / "annotations.zip.part"

    if zip_path.exists() and not force:
        print(f"Found existing archive: {zip_path} ({zip_path.stat().st_size / (1024 * 1024):.1f} MB)")
        return zip_path

    if force and tmp_path.exists():
        tmp_path.unlink()

    print(f"Fetching {ANNOTATIONS_URL}")
    total_size = 0
    chunk_size = 1024 * 1024  # 1 MB

    for attempt in range(1, max_retries + 1):
        downloaded = tmp_path.stat().st_size if tmp_path.exists() else 0
        if total_size > 0 and downloaded >= total_size:
            break

        headers = {}
        if downloaded > 0:
            headers["Range"] = f"bytes={downloaded}-"

        req = urllib.request.Request(ANNOTATIONS_URL, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                status = getattr(resp, "status", 200)
                content_len = resp.headers.get("Content-Length")
                if status == 206:
                    content_range = resp.headers.get("Content-Range", "")
                    if "/" in content_range:
                        total_size = int(content_range.split("/")[-1])
                    elif content_len:
                        total_size = downloaded + int(content_len)
                    mode = "ab"
                else:
                    # Server ignored Range and restarted from byte 0
                    downloaded = 0
                    if content_len:
                        total_size = int(content_len)
                    mode = "wb"

                if attempt == 1 or downloaded == 0:
                    mb_total = total_size / (1024 * 1024) if total_size else 0.0
                    print(f"Total size: {mb_total:.1f} MB (resuming from {downloaded / (1024 * 1024):.1f} MB)")
                else:
                    print(f"Resuming at {downloaded / (1024 * 1024):.1f} MB (attempt {attempt}/{max_retries})")

                last_printed_mb = -10
                with open(tmp_path, mode) as f:
                    while True:
                        chunk = resp.read(chunk_size)
                        if not chunk:
                            break
                        f.write(chunk)
                        downloaded += len(chunk)
                        mb_done = downloaded / (1024 * 1024)
                        if int(mb_done) - last_printed_mb >= 10 or (total_size and downloaded >= total_size):
                            last_printed_mb = int(mb_done)
                            if total_size > 0:
                                pct = min(100.0, downloaded * 100.0 / total_size)
                                print(f"  {mb_done:6.1f} / {total_size / (1024 * 1024):6.1f} MB ({pct:5.1f}%)", flush=True)
                            else:
                                print(f"  {mb_done:6.1f} MB", flush=True)

            if total_size == 0 or downloaded >= total_size:
                break
            print(f"Connection ended early at {downloaded} / {total_size} bytes; retrying...")
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            print(f"Download error on attempt {attempt}/{max_retries}: {exc}")
            if attempt == max_retries:
                raise
            time.sleep(min(10, attempt * 2))

    if total_size > 0 and tmp_path.stat().st_size < total_size:
        raise RuntimeError(
            f"Incomplete download after {max_retries} attempts: "
            f"{tmp_path.stat().st_size} / {total_size} bytes"
        )

    shutil.move(str(tmp_path), str(zip_path))
    print(f"Saved {zip_path} ({zip_path.stat().st_size / (1024 * 1024):.1f} MB)")
    return zip_path


def extract_annotations(zip_path: Path, out_dir: Path, all_classes: bool = False, force: bool = False) -> Path:
    if out_dir.exists() and any(out_dir.rglob("*.json")) and not force:
        print(f"Annotations already extracted in {out_dir}")
        return out_dir

    out_dir.mkdir(parents=True, exist_ok=True)
    wanted = {f"{cls}.json" for cls in TARGET_CLASSES}

    with zipfile.ZipFile(zip_path, "r") as zf:
        members = zf.namelist()
        if all_classes:
            selected = [m for m in members if not m.endswith("/")]
        else:
            selected = [m for m in members if Path(m).name in wanted]
            # Fallback to extracting everything if filenames differ from <class>.json
            if not selected:
                selected = [m for m in members if not m.endswith("/")]

        print(f"Archive contains {len(members)} entries; extracting {len(selected)} file(s) to {out_dir} ...")
        for i, member in enumerate(selected, 1):
            zf.extract(member, out_dir)
            print(f"  [{i}/{len(selected)}] {member}")

    return out_dir


def main() -> None:
    parser = argparse.ArgumentParser(description="Download HaGRIDv2 annotations with landmarks.")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR, help="Directory to store downloaded data")
    parser.add_argument("--all-classes", action="store_true", help="Extract all 34 classes instead of only the 11 target classes")
    parser.add_argument("--force", action="store_true", help="Re-download and re-extract even if files exist")
    args = parser.parse_args()

    zip_path = download_annotations(args.data_dir, force=args.force)
    extract_annotations(zip_path, args.data_dir / "annotations", all_classes=args.all_classes, force=args.force)


if __name__ == "__main__":
    main()
