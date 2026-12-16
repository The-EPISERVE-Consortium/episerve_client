# Python library

The package `episerve_client` offers the functions of the command line tool to Python code.
It is not on PyPI; use it from a copy of the repository:

```bash
git clone https://github.com/The-EPISERVE-Consortium/episerve_client.git
cd episerve_client
pip install -r requirements.txt
```

and run your code from that folder, or add the folder to `PYTHONPATH`.

## Connect

```python
from episerve_client import EpiserveClient

client = EpiserveClient(
    api_url="https://api.episerve.zib.de",
    ckan_url="https://data.episerve.zib.de",
    doip_url="https://doip.episerve.zib.de",
    api_key=None,          # a token, for functions that change something
)
```

The library does not read `.env`; pass the addresses and the token yourself. A token comes
from `client.api.get_token(email, password)["token"]` and is valid for one day.

Every function returns the server's JSON answer as Python objects. On an error it raises
`httpx.HTTPStatusError`; `error.response.status_code` and `error.response.text` say why.

## Data, models and runs

```python
datasets = client.list_datasets()
models = client.list_models()
runs = client.list_runs()

details = client.item_show("Q1748526042817")
components = client.item_list_components("Q1748526042817")
client.item_download("Q1748526042817", "output/predictions.tsv", "predictions.tsv")

client.check_model_config("model__prediction__generic__timesfm",
                          {"history_length": 52, "prediction_length": 4})
result = client.trigger_model_run({
    "model_image": "ghcr.io/the-episerve-consortium/model__prediction__grippeweb__baseline-nullmodel",
    "input_data_files": [
        ["https://doip.episerve.zib.de/doip/retrieve/Q3274128860531/GrippeWeb_Daten_des_Wochenberichts.parquet",
         "input.parquet"],
    ],
    "config": {"horizon_weeks": 4, "n_reference_weeks": 4},
})
run = client.get_run(result["run_id"])

import json
client.validate(json.load(open("model-card.json")))      # the spec its conformsTo names (here model-card)
client.list_schemas()                             # specs, versions, schema addresses
```

## Benchmarks

```python
boards = client.list_benchmarks()
board = client.get_leaderboard(3, rank_by="mae")

draft = client.create_benchmark("Flu", "Q9493814122238", "viruslast_normalisiert", "datum",
                                "2026-04-01", "2026-09-30",
                                filter_column="typ", filter_value="Influenza A+B")
client.check_benchmark(draft["id"])
client.update_benchmark(draft["id"], test_end="2026-08-31")
client.finalize_benchmark(draft["id"])
spec = client.get_benchmark_run_spec(draft["id"])   # same shape as a model-run request
client.add_benchmark_entry(draft["id"], "Q1788513584728")
```

A draft has a QID (`draft["qid"]`) and is public from the moment it is created; its history is permanent.
`client.publish_benchmark(id)` makes a private draft public, and `client.delete_benchmark(id)` removes a
draft that was never finalized from the catalog.

## Pathogen cards

```python
cards = client.list_pathogen_cards("all")           # published | draft | all
card = client.get_pathogen_card("Q0591625990785")
evidence = client.get_pathogen_evidence("Q8256210769484", parameter="hospitalisation_risk", age=85)
overview = client.get_pathogen_model_parameters("Q8256210769484")          # sir, seir: ready per subtype
seir = client.get_pathogen_model_parameters("Q8256210769484", "seir", subtype="delta")

# changes need a token with the right 'pathogen-cards'
Q = "Q8256210769484"
answer = client.add_pathogen_card_records(Q, [record], dry_run=True)
client.update_pathogen_card_record(Q, "ev-0042", {"notes": "Table 2."})
client.exclude_pathogen_card_record(Q, "ev-0042", "duplicate of ev-0017")
client.review_pathogen_card_records(Q, ["ev-0136", "ev-0137"])
client.publish_pathogen_card(Q)

stored = client.get_pathogen_card_document(Q)      # card, fdo and version, for editing
client.replace_pathogen_card(Q, edited_card, stored["version"], dry_run=True)
client.get_pathogen_card_history(Q, "ev-0042")
```

The rules the server applies are described in [Pathogen cards](pathogen-cards.md).

## Scenario cards

```python
scenarios = client.list_scenario_cards("all")       # published | draft | all
scenario = client.get_scenario_card("Q2455992909918")   # with valid, issues, pathogen_card_checked
pin = client.pin_pathogen_card("Q8256210769484")["pin"]  # {"qid", "commit", "version", "sha256"} of the latest published version

# changes need a token with the right 'scenario-cards'
client.create_scenario_card("Scenario card: ...", card, dry_run=True)
stored = client.get_scenario_card_document("Q2455992909918")  # card, fdo and version, for editing
client.replace_scenario_card("Q2455992909918", edited, stored["version"])
client.update_scenario_card("Q2455992909918", {"description": "..."})
client.put_scenario_card_pdf("Q2455992909918", open("report.pdf", "rb").read(), title="Scenario report")
client.get_scenario_card_pdf("Q2455992909918")   # bytes
client.publish_scenario_card("Q2455992909918")
client.withdraw_scenario_card("Q2455992909918", "1.0", "wrong population")
```

See [Scenario cards](scenario-cards.md).

## One service only

The three services also have their own clients:

```python
from episerve_client import EpiserveApiClient, EpisserveCkanClient, EpiserveDoipClient

api = EpiserveApiClient("https://api.episerve.zib.de", api_key=token)
```

`client.api`, `client.ckan` and `client.doip` are these objects. `EpiserveApiClient` holds
every function of the API server, including some the combined client does not pass through.
