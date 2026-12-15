import tomllib
from pathlib import Path

project = "Nido"
with (Path(__file__).resolve().parents[1] / "pyproject.toml").open("rb") as metadata:
    release = tomllib.load(metadata)["project"]["version"]
html_title = f"{project} {release}"
language = "zh_CN"
root_doc = "index"

extensions = ["myst_parser"]
myst_heading_anchors = 4
include_patterns = ["index.md", "AGENTS.md", "docs/**"]
exclude_patterns = ["docs/_build"]

html_theme = "furo"
