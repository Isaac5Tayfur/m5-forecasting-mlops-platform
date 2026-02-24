"""Zip extraction utilities for the Kaggle M5 dataset.

This module extracts the required CSV files from the Kaggle M5 zip into:
  - data/raw/m5/

Design goals:
- Idempotent (safe to re-run).
- No argparse side-effects when imported (callable from Typer CLI).
- Works on Windows host and inside Docker.
"""

from __future__ import annotations

import os
import shutil
import zipfile
from pathlib import Path
from typing import Iterable

from src.utils.logs import logger
from src.utils.config import config
from src.utils.env import get_project_root


REQUIRED_FILES = {
    "calendar.csv",
    "sell_prices.csv",
    "sales_train_validation.csv",
    "sales_train_evaluation.csv",
    "sample_submission.csv",
}


def _get_downloads_folder() -> Path:
    """Best-effort detection of the user's Downloads folder (Windows + fallback)."""
    if os.name == "nt":
        try:
            import winreg  # type: ignore

            sub_key = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders"
            downloads_guid = "{374DE290-123F-4565-9164-39C4925E467B}"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, sub_key) as key:
                location = winreg.QueryValueEx(key, downloads_guid)[0]
            return Path(location)
        except Exception:
            # Fallback to HOME/Downloads
            return Path.home() / "Downloads"
    return Path.home() / "Downloads"


def _zip_contains_required_files(zip_path: Path) -> bool:
    """True if zip contains all REQUIRED_FILES by basename (ignores folders inside the zip)."""
    try:
        with zipfile.ZipFile(zip_path, "r") as z:
            members = set(Path(m).name for m in z.namelist())
        return REQUIRED_FILES.issubset(members)
    except Exception:
        return False


def _find_first_zip(candidates: Iterable[Path]) -> Path | None:
    """Pick the newest valid M5 zip (contains REQUIRED_FILES)."""
    valid = [
        p for p in candidates
        if p.is_file() and p.suffix.lower() == ".zip" and _zip_contains_required_files(p)
    ]
    if not valid:
        return None
    valid.sort(key=lambda p: p.stat().st_mtime, reverse=True)  # newest first
    return valid[0]


def extract_zips(force: bool = False) -> Path:
    """Extract the M5 zip into data/raw/m5 and return the extraction directory.

    The function searches for a zip file in:
      1) data/zips/ (recommended)
      2) the user's Downloads folder

    Parameters
    ----------
    force:
        If True, clears the extraction directory before extracting.

    Returns
    -------
    Path
        The directory where CSVs were extracted (data/raw/m5).

    Raises
    ------
    FileNotFoundError
        If no M5 zip is found in the supported locations.
    """
    root = get_project_root()
    zips_dir = root / config["paths"]["data_raw"] / ".." / "zips"
    zips_dir = zips_dir.resolve()
    raw_dir = root / config["paths"]["data_raw"] / "m5"

    # Find candidate zip(s)
    candidates = sorted(zips_dir.glob("*.zip")) if zips_dir.exists() else []
    if not candidates:
        dl = _get_downloads_folder()
        candidates = sorted(dl.glob("*.zip")) if dl.exists() else []

    zip_path = _find_first_zip(candidates)
    if zip_path is None:
        raise FileNotFoundError(
            "No valid Kaggle M5 zip found. Place it in data/zips/ (recommended) or your Downloads folder."
        )

    raw_dir.mkdir(parents=True, exist_ok=True)
    if force and raw_dir.exists():
        shutil.rmtree(raw_dir)
        raw_dir.mkdir(parents=True, exist_ok=True)

    logger.info("Extracting zip: %s", zip_path)

    with zipfile.ZipFile(zip_path, "r") as z:
        members = z.namelist()
        # Some zips contain folders; normalize by basename.
        for member in members:
            base = Path(member).name
            if base in REQUIRED_FILES:
                dest = raw_dir / base
                if dest.exists() and not force:
                    continue
                # Extract to a temp folder then move to ensure clean paths.
                z.extract(member, path=raw_dir)
                extracted_path = raw_dir / member
                if extracted_path.exists() and extracted_path != dest:
                    extracted_path.replace(dest)
                    # Cleanup empty directories that zipfile may have created
                    try:
                        parent = extracted_path.parent
                        while parent != raw_dir and parent.exists() and not any(parent.iterdir()):
                            parent.rmdir()
                            parent = parent.parent
                    except Exception:
                        pass

    missing = [f for f in REQUIRED_FILES if not (raw_dir / f).exists()]
    if missing:
        logger.warning("Some expected files were not found after extraction: %s", missing)

    logger.info("Extraction complete: %s", raw_dir)
    return raw_dir


if __name__ == "__main__":
    extract_zips(force=False)
