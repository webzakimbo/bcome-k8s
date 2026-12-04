"""The developer guide shipped with bcome, installed into a workspace with `bcome guide [DIR]`."""
from __future__ import annotations

from importlib import resources
from pathlib import Path

DEFAULT_DIR = Path("docs") / "bcome"

GUIDE_FILES: tuple[str, ...] = (
    "README.md",
    "01-setup.md",
    "02-project-layout.md",
    "03-networks.md",
    "04-settings.md",
    "05-navigation.md",
    "06-commands.md",
    "07-views.md",
    "08-plugins.md",
    "09-troubleshooting.md",
    "10-agents.md",
    "11-full-screen.md",
)


def guide_text(name: str) -> str:
    if name not in GUIDE_FILES:
        raise KeyError(name)
    return resources.files(__package__).joinpath(name).read_text(encoding="utf-8")


def install_guide(target: Path, force: bool = False) -> tuple[list[Path], list[Path]]:
    """Copy the guide into `target`. Returns (written, kept); existing files are kept unless `force`."""
    target.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    kept: list[Path] = []
    for name in GUIDE_FILES:
        path = target / name
        if path.exists() and not force:
            kept.append(path)
            continue
        path.write_text(guide_text(name), encoding="utf-8")
        written.append(path)
    return written, kept
