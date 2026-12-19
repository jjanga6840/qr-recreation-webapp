"""게임 플러그인 자동 발견/등록.

`games/` 폴더에 `GameBase` 를 상속한 클래스가 들어 있는 .py 파일을 두기만 하면
서버가 다시 시작될 때 자동으로 게임 목록에 추가된다.
(파일 이름이 `_` 로 시작하는 것, base.py, index.py 는 건너뛴다.)
"""
from __future__ import annotations

import importlib
import inspect
import os
import pkgutil

from games.base import GameBase

_DIR = os.path.dirname(os.path.abspath(__file__))
_REGISTRY: dict[str, type] = {}
_ORDER: list[str] = []


def discover_games() -> dict[str, type]:
    global _REGISTRY, _ORDER
    found: dict[str, type] = {}
    for modinfo in pkgutil.iter_modules([_DIR]):
        name = modinfo.name
        if name.startswith("_") or name in ("base", "index", "data"):
            continue
        try:
            module = importlib.import_module(f"games.{name}")
        except Exception as exc:  # 플러그인 하나가 고장 나도 나머지는 살린다
            print(f"[games] '{name}' 로드 실패: {exc}")
            continue
        for _, obj in inspect.getmembers(module, inspect.isclass):
            if obj is GameBase or not issubclass(obj, GameBase):
                continue
            if getattr(obj, "id", ""):
                found[obj.id] = obj
    _ORDER = sorted(found.keys(), key=lambda gid: (getattr(found[gid], "order", 100), gid))
    _REGISTRY = {gid: found[gid] for gid in _ORDER}
    return _REGISTRY


def list_games() -> list[dict]:
    if not _REGISTRY:
        discover_games()
    out = []
    for gid in _ORDER:
        cls = _REGISTRY[gid]
        out.append({
            "id": cls.id,
            "name": cls.name,
            "emoji": cls.emoji,
            "description": cls.description,
            "order": cls.order,
            "color": cls.color,
        })
    return out


def get_game_class(game_id: str):
    if not _REGISTRY:
        discover_games()
    return _REGISTRY.get(game_id)


# 서버 시작 시 한 번 자동 등록
discover_games()
