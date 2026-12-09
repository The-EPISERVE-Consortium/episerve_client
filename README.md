# episerve_client

Command line tool and Python library for the EPISERVE epidemiological surveillance platform:
find data, run and compare models, and read and maintain pathogen cards, scenario cards and publications.

**Documentation: <https://the-episerve-consortium.github.io/episerve_client/>**

## Install

Download the program for your system from the
[latest release](https://github.com/The-EPISERVE-Consortium/episerve_client/releases/latest).
On Linux:

```bash
curl -fsSL -o ~/.local/bin/episerve \
  https://github.com/The-EPISERVE-Consortium/episerve_client/releases/latest/download/episerve-client-linux
chmod +x ~/.local/bin/episerve
```

For macOS and Windows, see [Getting started](https://the-episerve-consortium.github.io/episerve_client/getting-started/).

## Set up

Create a `.env` file in the folder where you work:

```env
EPISERVE_API_URL=https://api.episerve.zib.de
EPISERVE_CKAN_URL=https://data.episerve.zib.de
EPISERVE_DOIP_URL=https://doip.episerve.zib.de
```

## Use

```bash
episerve health
episerve list datasets
episerve item show Q3274128860531
episerve login -u <email> -p <password>      # for commands that change something
episerve -h                                  # all commands; episerve <command> -h for details
```

## Develop

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m pytest tests/
```

Building the program, releasing and the documentation are described in
[Development](https://the-episerve-consortium.github.io/episerve_client/development/).
