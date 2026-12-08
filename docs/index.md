# EPISERVE client

`episerve` is the command line tool for the EPISERVE epidemiological surveillance platform.
The same functions are available as a Python library.

With it you can:

- **find data**: list the datasets, models, model runs, pathogen and scenario cards in the catalog,
  show any item by its QID and download its files;
- **run models**: check a model configuration, start a run and follow it;
- **compare models**: design benchmarks, score finished runs and read the leaderboards;
- **work with pathogen cards**: read the published estimates of a pathogen, and add, correct,
  review and publish them;
- **work with scenario cards**: write, change and publish the start of a simulation, with values
  pinned to a pathogen card.

Reading needs no account. Starting runs and changing benchmarks or pathogen cards needs a
login.

## Quick start

```bash
episerve health                               # is the platform reachable?
episerve list datasets
episerve item show Q3274128860531             # one item by its QID
episerve login -u <email> -p <password>       # for commands that change something
```

[Install and set up the client](getting-started.md){ .md-button .md-button--primary }
[All commands](cli-reference.md){ .md-button }

## Help in the terminal

`episerve -h` lists all commands. `episerve <command> -h`, for example
`episerve benchmark create -h`, shows what a command does, its arguments, whether it needs a
login, the JSON fields it accepts and examples. The [CLI reference](cli-reference.md) is the
same text on one page.

## The platform

| Service | Address | Used for |
|---|---|---|
| API server | <https://api.episerve.zib.de> | almost every command; its interactive API documentation is at `/docs` |
| Catalog (CKAN) | <https://data.episerve.zib.de> | `item show` |
| DOIP server | <https://doip.episerve.zib.de> | `item list-components`, `item download` |
