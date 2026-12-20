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
