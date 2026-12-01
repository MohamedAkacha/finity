"""Guards the kombu/redis combination: a mismatch crashes the Celery worker at start-up."""
from importlib.metadata import version
from pathlib import Path

import pytest

PINS = Path(__file__).resolve().parents[2] / "requirements-pins.txt"


def _pins() -> dict[str, str]:
    out = {}
    for line in PINS.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "==" in line:
            name, ver = line.split("==")
            out[name.strip()] = ver.strip()
    return out


def test_pins_file_lists_kombu():
    assert "kombu" in _pins()


def test_installed_versions_match_pins():
    pytest.importorskip("kombu")
    for name, ver in _pins().items():
        assert version(name) == ver, f"{name} {version(name)} installed, {ver} pinned"


def test_kombu_accepts_installed_redis():
    pytest.importorskip("kombu")
    redis = pytest.importorskip("redis")
    major = int(redis.__version__.split(".")[0])
    kombu_minor = tuple(int(x) for x in version("kombu").split(".")[:2])
    if major < 6:
        assert kombu_minor < (5, 6), "kombu >= 5.6 requires redis-py >= 6.1"
