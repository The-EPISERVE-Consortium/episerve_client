"""Write docs/cli-reference.md from the CLI's own help texts.

The page holds the ``-h`` output of every command and subcommand, so the reference always
matches the code. The documentation workflow runs this before ``zensical build``; run it
yourself before ``zensical serve``. The generated file is not committed.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs" / "cli-reference.md"
INTRO = """# CLI reference

The help text of every command, as `episerve <command> -h` prints it. This page is generated
from the code on every build of the documentation, so it always matches the latest version.

"""


def _parser() -> argparse.ArgumentParser:
    os.environ["COLUMNS"] = "100"          # argparse wraps the help at this width
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from client_cli.main import _build_parser
    return _build_parser()


def _children(parser: argparse.ArgumentParser) -> list[tuple[str, argparse.ArgumentParser]]:
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return list(action.choices.items())
    return []


def _help(parser: argparse.ArgumentParser, *, top: bool = False) -> str:
    # The binary is installed as 'episerve'; the help texts call it by its package name.
    text = parser.format_help().replace("episerve-client", "episerve").rstrip()
    if not top:     # the global options are listed once, under 'episerve'
        sections = text.split("\n\n")
        text = "\n\n".join(s for s in sections if not s.startswith("global options (also accepted"))
    return text


def _walk(parser, path: list[str], level: int, out: list[str]) -> None:
    for name, child in _children(parser):
        title = " ".join(path + [name])
        out += [f"{'#' * level} `episerve {title}`", "", "```text", _help(child), "```", ""]
        _walk(child, path + [name], min(level + 1, 4), out)


def render() -> str:
    parser = _parser()
    out = ["## `episerve`", "", "The global options work before or after any command.", "",
           "```text", _help(parser, top=True), "```", ""]
    _walk(parser, [], 2, out)
    return INTRO + "\n".join(out)


if __name__ == "__main__":
    PAGE.write_text(render(), encoding="utf-8")
    print(f"wrote {PAGE.relative_to(ROOT)}")
