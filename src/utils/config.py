from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterator, ItemsView, KeysView, ValuesView, Union

import yaml

from src.utils.env import get_project_root


class Config:
    """Project configuration loader (YAML), designed to fail fast.

    The config is resolved relative to the project root (auto-detected via get_project_root()).
    """

    def __init__(self, config_path: Union[str, Path] = "configs/default.yaml") -> None:
        self.root: Path = get_project_root()
        self.config_path: Path = (self.root / config_path).resolve()
        self.params: Dict[str, Any] = self._load_config()

    def _load_config(self) -> Dict[str, Any]:
        if not self.config_path.exists():
            raise FileNotFoundError(f"Config file not found at: {self.config_path}")

        with self.config_path.open("r", encoding="utf-8") as f:
            data = yaml.safe_load(f)

        if not isinstance(data, dict):
            raise ValueError(f"Config root must be a mapping/dict. Got: {type(data).__name__}")

        return data

    def __getitem__(self, key: str) -> Any:
        return self.params[key]

    def get(self, key: str, default: Any = None) -> Any:
        return self.params.get(key, default)

    def __contains__(self, key: object) -> bool:
        return key in self.params

    def __iter__(self) -> Iterator[str]:
        return iter(self.params)

    def __len__(self) -> int:
        return len(self.params)

    def keys(self) -> KeysView[str]:
        return self.params.keys()

    def items(self) -> ItemsView[str, Any]:
        return self.params.items()

    def values(self) -> ValuesView[Any]:
        return self.params.values()


config = Config()
