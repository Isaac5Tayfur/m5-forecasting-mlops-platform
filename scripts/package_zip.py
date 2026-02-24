from __future__ import annotations

import zipfile
from pathlib import Path


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    out_dir = root / "dist"
    out_dir.mkdir(exist_ok=True)
    zip_path = out_dir / "m5_forecasting_source_only.zip"

    # Directories that should never be shipped in a "source-only" distribution
    exclude_dirnames = {
        ".git",
        ".venv",
        "__pycache__",
        ".pytest_cache",
        ".ruff_cache",
        ".mypy_cache",
        ".vscode",
        ".idea",
        ".mlflow",
        "dist",
    }

    # Files that should never be shipped (secrets / local env)
    exclude_files = {
        ".env",
        "airflow/.env",
    }

    # Helper: keep only directory "stubs" for these folders
    def _is_allowed_stub(rel: str) -> bool:
        # Keep placeholders that preserve folder structure in a zip
        name = rel.split("/")[-1]
        if name == ".gitkeep":
            return True
        if name.lower() in {"readme.md", "readme.txt"}:
            return True
        return False

    def should_exclude(p: Path) -> bool:
        rel = p.relative_to(root).as_posix()
        parts = rel.split("/")

        # Exclude any file if any parent directory is in exclude_dirnames
        if any(part in exclude_dirnames for part in parts):
            return True

        # Exclude secrets by exact relative path
        if rel in exclude_files:
            return True

        # Exclude OS/bytecode junk
        if rel.endswith((".pyc", ".pyo")) or parts[-1] in {".DS_Store", "Thumbs.db"}:
            return True

        # Exclude runtime-heavy folders but keep stubs
        # data/*: keep only .gitkeep/README to preserve structure (e.g., data/zips/.gitkeep)
        if rel.startswith("data/") and not _is_allowed_stub(rel):
            return True

        # outputs/*: keep only .gitkeep/README
        if rel.startswith("outputs/") and not _is_allowed_stub(rel):
            return True

        # Exclude generated model artifacts if they exist locally
        # (repo can create them at runtime; they should not be shipped)
        if rel.startswith("models/artifacts/"):
            # allow stub if you have it
            if _is_allowed_stub(rel):
                return False
            return True

        # Optional: exclude large archives anywhere (safety net)
        # Keep only if you intentionally ship sample archives (usually you don't).
        if rel.endswith(".zip") and not rel.startswith("docker/"):
            return True

        return False

    if zip_path.exists():
        zip_path.unlink()

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for p in root.rglob("*"):
            if p.is_dir():
                continue
            if should_exclude(p):
                continue
            z.write(p, p.relative_to(root).as_posix())

    print(f"Created: {zip_path}")


if __name__ == "__main__":
    main()
