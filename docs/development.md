# Development

## Run from the source code

```bash
git clone https://github.com/The-EPISERVE-Consortium/episerve_client.git
cd episerve_client
python -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python client_cli/main.py health
```

Run from source, the client looks for `.env` in the `client_cli` folder and the folders above
it, not in the current folder.

## Tests

```bash
.venv/bin/python -m pytest tests/ -v
```

## Build the program

```bash
.venv/bin/pip install pyinstaller
.venv/bin/pyinstaller --onefile --name episerve client_cli/main.py
# the program is dist/episerve
```

## Interactive input

`run write-config` asks questions when a terminal is attached. It uses the standard library
(`input()`, with prompts on standard error) and no prompt library: the program is a PyInstaller
binary, and a dependency would add size for plain line input. The prompts live in
`client_cli/write_config.py`, apart from the request building, validation and file writing, so
that the tests need no terminal.

## Release

Push a tag such as `v0.1.21`. The workflow `build-binary.yml` runs the tests, writes the
version into `episerve_client/version.py`, builds the programs for Linux, macOS and Windows
and publishes them as a GitHub release. The update check never offers versions with `rc` in
the tag.

## Documentation

This site is built with [Zensical](https://zensical.org) from the folder `docs/` and the
settings in `zensical.toml`. The workflow `docs.yml` publishes it on GitHub Pages on every
push to `main`.

```bash
.venv/bin/pip install -r requirements.txt -r requirements-docs.txt
.venv/bin/python scripts/gen_cli_reference.py     # writes docs/cli-reference.md
.venv/bin/zensical serve                          # http://localhost:8000, reloads on every change
.venv/bin/zensical build --clean --strict         # what the workflow runs
```

The [CLI reference](cli-reference.md) is generated from the help texts in
`client_cli/main.py` by `scripts/gen_cli_reference.py`; the generated page is not committed.
To change it, change the help texts.

The look follows the [EPISERVE website](https://episerve.zib.de/). The colours and shapes are
in `docs/stylesheets/episerve.css`; `docs/assets/` holds the favicon, the wordmark (the letters
outlined from Inter Bold) and the Inter fonts (SIL Open Font License, `fonts/OFL.txt`). The site
loads nothing from other servers, not even fonts from Google (`font = false`). The same files are
in the documentation of `episerve_api_server`; when you change one, copy it to the other. Zensical is pinned
in `requirements-docs.txt`, because the stylesheet also styles some of the theme's own classes:
after raising the version, check the look before pushing.
