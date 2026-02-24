import logging
from pathlib import Path
from dotenv import load_dotenv

logger = logging.getLogger(__name__)
_ENV_LOADED = False


def get_project_root() -> Path:
    """
    Returns the project root directory.
    Walks up from the current file until it finds 'README.md' or 'requirements.txt'.
    """
    current_path = Path(__file__).resolve()
    for parent in [current_path] + list(current_path.parents):
        if (parent / "README.md").exists() or (parent / "requirements.txt").exists():
            return parent
    # Fallback if not found (assuming src/utils/env.py structure)
    return current_path.parent.parent.parent


def load_env(*, verbose: bool = False) -> None:
    """
    Loads the .env file from the project root if present.

    - In Docker/CI/Prod it's normal that .env is not present; configuration should come
      from environment variables (Compose/K8s/CI secrets).
    - Does NOT override already-set environment variables.
    """
    global _ENV_LOADED
    if _ENV_LOADED:
        return

    root = get_project_root()
    env_path = root / ".env"

    if env_path.exists():
        load_dotenv(env_path, override=False)
        if verbose:
            logger.info("Loaded .env from %s", env_path)
        else:
            logger.debug("Loaded .env from %s", env_path)
    else:
        # Silent by default; only visible if you set logging to DEBUG.
        logger.debug("No .env found at %s (OK). Using process env vars.", env_path)

    _ENV_LOADED = True
