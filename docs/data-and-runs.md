# Data, models and runs

Every item on the platform (a dataset, a model, a model run, a pathogen or scenario card) has a QID such as
`Q1748526042817`. The `list` commands print them.

## Find data

EPISERVE collects public data on infectious diseases, such as case numbers, wastewater measurements
and vaccination rates. Every dataset can be downloaded as a file, without an account.

To download a dataset, here the laboratory-confirmed influenza cases:

```bash
episerve list datasets                          # find the dataset and its QID
episerve item list-components Q8399965930733    # see which files it has
episerve item download Q8399965930733 IfSG_Influenzafaelle.parquet -o influenza.parquet
```

The other kinds of items are listed the same way:

```bash
episerve list datasets                  # processed datasets: QID, name, description, DOIP link
episerve list models                    # forecast models: image, tag, parameters
episerve list runs                      # model runs: status, times, input and output files
episerve list pathogen-cards            # see Pathogen cards
episerve list scenario-cards            # see Scenario cards
```

Show one item and download its files:

```bash
episerve item show Q1748526042817                 # the full catalog record
episerve item list-components Q1748526042817      # its files
episerve item download Q1748526042817 output/predictions.tsv -o predictions.tsv
episerve item download Q1748526042817 output/predictions.tsv | head    # to stdout
```

The component id is what `item list-components` prints, for example
`output/predictions.tsv` for a model run, `input.parquet` or `benchmark-definition.json` for a
benchmark, and `model-card.json` for a model.

## Run a model

### 1. Check the configuration

Each model declares its parameters in its model card. `check-config` checks a configuration
against them (types, ranges, required and unknown keys) and starts nothing. It prints `valid`,
the problems a run would be refused with, and the configuration with the defaults filled in.

```bash
episerve check-config model__prediction__generic__timesfm '{"history_length": 52, "prediction_length": 4}'
episerve check-config Q7611536028271 config.json
```

The exit code is 1 when the configuration is invalid.

### 2. Start the run

The request is a JSON file. `write-config` prepares it: it asks for the model, the input files and
the model's parameters, checks the parameters against the model card and writes the file. It starts
nothing, changes nothing on the platform and needs no login.

```bash
episerve run write-config -o params.json
```

Everything it asks for can also be given as options, which is what scripts and agents use:

```bash
episerve run write-config --model Q7611536028271 \
  --input 'input.parquet=https://doip.episerve.zib.de/doip/retrieve/Q8399965930733/IfSG_Influenzafaelle.parquet' \
  --config '{"history_length": 52, "prediction_length": 4}' \
  -o params.json
```

| Option | Meaning |
|---|---|
| `--model` | the registered model, by QID or name |
| `--input <name>=<address>` | an input file: the name the model sees, then a DOIP retrieve address or a `lakefs://` address. Repeat for more files |
| `--sql <name>=<query>` | a DuckDB query on the table `df` for the input of that name |
| `--config` | the model's own parameters, as JSON or a file |
| `--from-spec <file>` | start from the output of `benchmark run-spec`: its inputs, queries and parameters are kept, and a conflicting `--input`, `--sql` or `--config` is refused |
| `--model-tag`, `--model-digest` | select the image tag, or pin the image |
| `-o <file>` | the file to write; `-` writes to standard output. An existing file is only overwritten with `--force` |

Without a terminal, or when values are missing in a script, the command names the missing option
and stops instead of waiting for input. With a terminal it asks. Choosing a dataset file needs the
DOIP server (`EPISERVE_DOIP_URL`); an address given with `--input` does not.

An input address is checked before anything is written: a DOIP address needs a QID (in capital letters) and a file path
(`https://<host>/doip/retrieve/<QID>/<file>`), a `lakefs://` address needs repository, branch and path
(`lakefs://<repo>/<branch>/<path>`), none of the parts may be empty, and the only supported query is
`?version=<commit>` (lowercase hexadecimal; uppercase commit ids are not found).

An input file may not be called `config.json`: the model's own settings are stored under that name in
the same folder. A DOIP address is read by the model runner by its QID and file name from the platform's own storage,
whatever its host. `write-config` therefore only accepts a DOIP address on the host the platform lists
for its own datasets and models; `--doip-url` does not change that. If the platform lists no such host,
`write-config` refuses DOIP addresses unless you pass `--allow-unverified-host`. The runner also uses
the file path of a DOIP address as written, without decoding it, so a file whose name needs URL
encoding (spaces, `%`, `#`) cannot be used as an input. With `--from-spec`, `--config`
is only needed to add parameters the spec does not fix; the spec's configuration, even an empty
one, is checked against the model card.

What is checked: the parameters, against the model card. If the card declares no parameters, the
file is still written, with a warning that nothing was checked. What is not checked: that the input
files have the columns and the format the model expects. An address without `?version=` is not
pinned in the file; the model runner then tries to pin the current version when the run starts,
which can fail, so a saved file does not by itself make a run reproducible.

Before starting a run, you can check its request without submitting it:

```bash
episerve run start params.json --dry-run
```

The API checks the request, your permission to start runs and, where available, model parameters
against the current model card. It reports whether the parameters were checked; an unknown model,
a missing schema or a digest-pinned image leaves them unchecked. A login with run permission is
required. The client exits non-zero if model parameters could not be checked. The dry run does not
check input availability, whether the data fits the model, the image
or execution. A successful check does not guarantee that a run will succeed.

Starting a run needs a [login](getting-started.md#log-in). Pass the request as a JSON file or
as inline JSON:

```bash
episerve run start params.json
```

```json title="params.json"
{
  "model_image": "ghcr.io/the-episerve-consortium/model__prediction__grippeweb__baseline-nullmodel",
  "model_tag": "latest",
  "input_data_files": [
    ["https://doip.episerve.zib.de/doip/retrieve/Q3274128860531/GrippeWeb_Daten_des_Wochenberichts.parquet",
     "input.parquet"]
  ],
  "config": {"horizon_weeks": 4, "n_reference_weeks": 4}
}
```

| Field | Meaning |
|---|---|
| `model_image` | the model's container image |
| `model_tag` | image tag, default `latest` |
| `input_data_files` | a list of `[source, file name]` pairs. The source is a DOIP download address or a `lakefs://` address; the model sees the file under the given name |
| `config` | the model's own parameters (see step 1) |
| `data_transformation_sql` | optional: one DuckDB query per input file, run on a table `df`, to filter it before the model sees it |

The command returns at once with a `run_id`. That is the id of the submitted workflow, not the
QID of the run in the catalog; the QID exists once the run is registered. For a run on a fixed benchmark,
`episerve benchmark run-spec <id>` prints a ready-made request; see
[Benchmarks](benchmarks.md).

### 3. Follow it

```bash
episerve list runs               # the run appears with its QID once it is registered
episerve run show <run-QID>      # status, times, computation time, input and output files
```

When the run has finished, download its results with `item list-components` and
`item download`.

## Reproduce a run

Every run keeps the request it was started with as `input/config_prefect.json`: the input files with
the version of the data they were read at, the SQL, the parameters and the `model_digest`, which
identifies the exact container image. To run the same thing again, download it, turn it into a
request and start that. This needs [jq](https://jqlang.org/), and a
[login](getting-started.md#log-in) for the last step.

```bash
episerve item download Q1797369849529 input/config_prefect.json -o recorded.json

jq '{model_image, model_tag, model_digest, input_data_files, data_transformation_sql,
     config: (.config_json | fromjson)}' recorded.json > params.json

episerve run start params.json
```

This starts a new run with its own QID; the original stays as it is. To extend a run instead, edit
`params.json` before the last command, for example a value in `config`.

- `model_digest` takes precedence over `model_tag`. Delete it to run the image the tag points to today.
- An input address with `?version=...` is read at that version. Remove the `?version=...` to use the
  current data.
- A run from before digests were recorded has `model_digest: null` and runs the image its tag points to today.
- The results are only identical if the model is deterministic: check its model card for random seeds
  and for data it fetches while it runs.

## Validate a document

`validate` checks a JSON document against a platform spec from
[episerve_specs](https://github.com/The-EPISERVE-Consortium/episerve_specs). Without `--spec` it
takes the spec the document names in `conformsTo`; a metadata record (`<QID>.fdo.json`, with
`@type: DigitalObject`) without it is checked against `fdo`, an older benchmark definition
(`kind: episerve.benchmark-definition`) against `benchmark-definition`, anything else against `model-card`
(the model card, `model-card.json` in a model's repository). It prints `valid` and the issues, each with
its path in the document. The exit code is 1 when there are errors.

```bash
episerve validate model-card.json                     # a model card
episerve validate Q6815749968914.fdo.json      # a metadata record: spec fdo
episerve validate model-card.json --spec model-card --spec-version 1
episerve validate card.json --spec pathogen-card
```
