"""Static checks of the Docker server-mode files (image, ignore list, compose example)."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent.parent


def _read(rel: str) -> str:
    """Return the text of a repository file."""
    return (ROOT / rel).read_text(encoding="utf-8")


def test_dockerfile_essentials():
    """The image runs the server mode as uid 1000 on the exe's Python version, with a health check."""
    text = _read("Dockerfile")
    assert "python:3.13.17-slim-bookworm" in text
    assert "NEWMONEY_MODE=server" in text
    assert "NEWMONEY_DATA_DIR=/data" in text
    assert "USER newmoney" in text
    assert "HEALTHCHECK" in text
    assert '--host", "0.0.0.0"' in text
    assert '"backend.serve"' in text
    assert "VOLUME /data" in text


def test_dockerfile_copies_only_whitelist():
    """Only the program files are copied, never the private data folders."""
    text = _read("Dockerfile")
    copies = [ln for ln in text.splitlines() if ln.startswith("COPY")]
    joined = "\n".join(copies)
    for forbidden in ("data", "backups", "imports", "dist", "docs/demo"):
        assert not re.search(rf"\b{re.escape(forbidden)}/?(\s|$)", joined.replace("requirements.txt", "")), forbidden
    assert "backend" in joined and "frontend" in joined and "VERSION" in joined


def test_dockerfile_filters_desktop_requirements():
    """Desktop-only packages are filtered out of the requirements installed in the image."""
    text = _read("Dockerfile")
    for name in ("pytest", "playwright", "pystray", "pillow"):
        assert name in text.lower()


def test_dockerignore_lists_private_folders():
    """The ignore list keeps the private folders out of the build context."""
    lines = {ln.strip().strip("/") for ln in _read(".dockerignore").splitlines()}
    for entry in ("data", "backups", "imports", "dist", ".venv", "docs/demo"):
        assert entry in lines, entry


def test_compose_example():
    """The compose example restarts by itself, mounts ./data and holds no secret."""
    text = _read("packaging/docker/compose.yaml")
    assert "unless-stopped" in text
    assert "newmoney:${NEWMONEY_VERSION}" in text
    assert "./data:/data" in text
    assert not re.search(r"(?i)password|token|secret", text)


def test_env_example_has_no_secret():
    """The .env example names the three variables and holds no secret."""
    text = _read("packaging/docker/.env.example")
    for key in ("NEWMONEY_VERSION", "NEWMONEY_ALLOWED_HOSTS", "NEWMONEY_TRUSTED_PROXIES"):
        assert key in text
    assert not re.search(r"(?i)password|token|secret", text)
