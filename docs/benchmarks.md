# Benchmarks

A benchmark fixes one data series, a test window and a version of the data. Model runs made
from it are scored once and ranked on its leaderboard, so models are compared on the same data.

Reading (`list`, `show`, `run-spec`, `leaderboard`) needs no login. Everything else needs a
[login](getting-started.md#log-in). Changing a draft and `retire` are for the benchmark's creator or
an administrator; `add-entry` and `remove-entry` are for administrators only (`HTTP 403` otherwise).

```mermaid
flowchart LR
  create --> check --> finalize --> run-spec --> trigger-model-run --> add-entry --> leaderboard
```

## Read leaderboards

```bash
episerve benchmark list                                # final benchmarks with their entry counts
episerve benchmark show 3
episerve benchmark leaderboard 3                       # ranked by interval_score
episerve benchmark leaderboard 3 --rank-by mae --all-runs
```

| `--rank-by` | Meaning | Best |
|---|---|---|
| `interval_score` (default) | width of the 80% interval plus a penalty for observations outside it | lowest |
| `mae` | mean absolute error | lowest |
| `rmse` | root mean squared error | lowest |
| `coverage` | share of observations inside the 80% interval | closest to 0.8 |

Each model appears once, with its best entry; `--all-runs` lists every entry.

## Design a benchmark

### 1. Create a draft

```bash
episerve benchmark create benchmark.json
```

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
episerve benchmark drafts                                   # your drafts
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
its leaderboard stays readable.

## Run a model on a benchmark

```bash
episerve benchmark run-spec 3 > spec.json
```

prints a model-run request with the benchmark's pinned input, the SQL, the file name and the
forecast length. Add `model_image` and the model's own `config`, then start it as in
[Run a model](data-and-runs.md#run-a-model):

```bash
episerve trigger-model-run spec.json
```

## Add the run to the leaderboard

Only administrators can add and remove entries. When the run has finished successfully:

```bash
episerve benchmark add-entry 3 Q1788513584728       # scores the run and adds it
episerve benchmark remove-entry 3 12                # entry id from the leaderboard
```

The run must have read its input at the benchmark's pinned version. It can take up to about an
hour after a run finishes until the catalog knows it; until then `add-entry` refuses it. If a
run is refused, the reason is printed and nothing is stored.
