# Benchmarks

A benchmark fixes one data series, a test window and a version of the data. Model runs made
from it are scored once and ranked on its leaderboard, so models are compared on the same data.

Reading (`list`, `show`, `run-spec`, `leaderboard`) needs no login; `show` needs one for a draft. Everything
else needs a [login](getting-started.md#log-in). Changing a draft, `delete` and `retire` are for the benchmark's
creator or an administrator; `publish` is for the draft's creator; `add-entry` and `remove-entry` are for administrators only (`HTTP 403` otherwise).

```mermaid
flowchart LR
  create --> check --> finalize --> run-spec --> trigger-model-run --> add-entry --> leaderboard
```

A benchmark is named by its QID (`Q1792274309877`, shown on its page in the Data & Model Hub) or by its
number (`3`, shown by `episerve benchmark list` and `episerve benchmark drafts`); both work in every command.
A benchmark has its QID from the moment it is created and keeps it when it is finalized. Only a private draft
has none (`qid` is `null`) and is named by its number.

## Read leaderboards

```bash
episerve benchmark list                                # final benchmarks with their entry counts
episerve benchmark show Q1792274309877
episerve benchmark leaderboard Q1792274309877                       # ranked by mae
episerve benchmark leaderboard Q1792274309877 --rank-by interval_score --all-runs
```

| `--rank-by` | Meaning | Best |
|---|---|---|
| `mae` (default) | mean absolute error | lowest |
| `interval_score` | width of the 80% interval plus a penalty for observations outside it | lowest |
| `rmse` | root mean squared error | lowest |
| `coverage` | share of observations inside the 80% interval | closest to 0.8 |

Each model appears once, with its best entry; `--all-runs` lists every entry.

## Design a benchmark

### 1. Create a draft

```bash
episerve benchmark create benchmark.json
```

!!! warning
    A draft is public at once: it gets a QID and is listed in the catalog, marked `[draft]`. Its history
    is permanent, also after the draft is [deleted](#4-publish-or-delete-a-draft). The same holds for a
    copy made with `benchmark copy`.

```json title="benchmark.json"
{
  "name": "Influenza A+B 2026",
  "dataset_qid": "Q9493814122238",
  "target_column": "viruslast_normalisiert",
  "date_column": "datum",
  "filters": [{"column": "typ", "value": "Influenza A+B"}],
  "test_start": "2026-04-01",
  "test_end": "2026-09-30"
}
```

Required: `name`, `dataset_qid`, `target_column`, `date_column`, `test_start`, `test_end`
(dates as `YYYY-MM-DD`). Optional:

| Field | Meaning |
|---|---|
| `description` | free text |
| `filters` | equality filters that together select a single series, e.g. `[{"column": "Bundesland_id", "value": "5"}]`. For one filter, `filter_column` and `filter_value` also work |
| `covariates` | further data whose columns are added to the model input, e.g. `[{"name": "wetter", "dataset_qid": "Q...", "date_column": "datum", "columns": ["temp"], "filters": [], "aggregation": "mean"}]`; aggregation is `mean`, `sum` or `last` |
| `history_start`, `history_end` | the history the model sees; an empty `history_end` means the last observation before `test_start` |
| `input_filename` | the file name the model sees, default `input.parquet` |

### 2. Check and change it

```bash
episerve benchmark check 3                                  # problems, warnings, forecast length, input SQL
episerve benchmark update 3 '{"test_end": "2026-08-31"}'    # drafts only; null clears an optional field
episerve benchmark drafts                                   # the drafts, with their qid
```

`check` reads the current data and stores nothing. Problems block finalizing.

### 3. Finalize it

```bash
episerve benchmark finalize 3
```

This pins the data version (the current lakeFS commit) and makes the benchmark unchangeable.

!!! note
    Unlike the web designer, `finalize` does not check whether the data changed since your
    `check`. It pins whatever the data is at that moment.

A final benchmark cannot be changed. To change one, copy it as a new draft:
`episerve benchmark copy 3`. `episerve benchmark retire 3` removes a benchmark from the lists;
its leaderboard stays readable. Retiring a public draft deletes it.

### 4. Publish or delete a draft

```bash
episerve benchmark publish 3                  # make a private draft public; permanent
episerve benchmark delete Q1792274309877      # remove a draft from the catalog
```

`publish` is for a private draft (`qid` is `null`): it gets a QID and is listed in the catalog marked
`[draft]`. Only its creator can publish it, and this cannot be undone. A private draft becomes public,
permanently, when its creator publishes or finalizes it (finalizing gives it a new QID); it cannot be copied
before it is published.

`delete` removes a draft from the catalog; the history of a public draft stays retrievable. Only the
draft's creator or an administrator can delete it. A benchmark that was ever finalized is not deleted
(`HTTP 409`): retire it instead. Neither command asks for confirmation.

## Run a model on a benchmark

A benchmark is a fixed forecasting task: everyone gets the same input data and predicts the same
period, so models can be compared fairly. Here you run a model on such a task; at the end you have a
forecast that can be scored and added to the leaderboard.

**1. Get the benchmark's settings**, here of the benchmark `Q1792274309877`:

```bash
episerve benchmark run-spec Q1792274309877 > spec.json
```

`spec.json` contains the input file at its pinned version, the SQL and, under `config`, the forecast
length.

**2. Add your model and its parameters**, here TimesFM with one year of history. Keep what is already
in `config`: it makes the model forecast the benchmark's test period. You can edit the file by hand
or use [jq](https://jqlang.org/):

```bash
jq '.model_image = "ghcr.io/the-episerve-consortium/model__prediction__generic__timesfm"
    | .config.history_length = 365' spec.json > params.json
```

Other models take other parameters; see [check the configuration](data-and-runs.md#1-check-the-configuration).

**3. Start the run.** This needs a [login](getting-started.md#log-in):

```bash
episerve trigger-model-run params.json
```

How to follow it is described under [Run a model](data-and-runs.md#3-follow-it). When the run has
finished, an administrator can [add it to the leaderboard](#add-the-run-to-the-leaderboard).

## Add the run to the leaderboard

Only administrators can add and remove entries. When the run has finished successfully:

```bash
episerve benchmark add-entry Q1792274309877 Q1788513584728       # scores the run and adds it
episerve benchmark remove-entry Q1792274309877 12                # entry id from the leaderboard
```

The run must have read its input at the benchmark's pinned version. It can take up to about an
hour after a run finishes until the catalog knows it; until then `add-entry` refuses it. If a
run is refused, the reason is printed and nothing is stored.
