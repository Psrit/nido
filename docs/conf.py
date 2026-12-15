import tomllib
from pathlib import Path

from markupsafe import Markup

project = "Nido"
copyright = "2026 Choco"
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
html_context = {
    "copyright": Markup('2026 <a href="https://github.com/Psrit/nido">Choco</a>')
}
html_static_path = ["_static"]
html_css_files = ["nido.css"]
