# Scenario cards

A scenario card describes the start of a simulation (t₀): the pathogen with its parameter
values, the population and the initial state. A value is either a record of a pathogen card,
pinned to one commit, or set by hand with its source. The format is the spec `scenario-card` of
[episerve_specs](https://github.com/The-EPISERVE-Consortium/episerve_specs/blob/main/src/episerve_specs/specs/scenario_card/README.md).
Runs cannot start from a scenario yet.

## Reading

A scenario card describes the starting point of an epidemic simulation: the pathogen and its
parameters, the population and who is infected at the start. Downloading it gives you these values
and their sources as one file, to use in your own model.

To download a card (no login needed):

```bash
episerve scenario-card export Q2455992909918 -o card.json
```

To find cards and check them:

```bash
episerve list scenario-cards --status all     # published (default), draft or all
episerve scenario-card show Q2455992909918 --release 1.0   # a published version
episerve scenario-card show Q2455992909918    # the card, validated; exits with 1 if invalid
```

`show` checks the card against the spec and against the pathogen card it pins: that card is read
at the pinned commit, its SHA-256 must match, and each record the scenario names must exist, be
about the parameter it fills and fit the scenario's subtype.

## What a scenario gives a model

A compartmental model needs R0, the latent period (SEIR only) and the infectious period, and a starting state.
`model-parameters` shows what the scenario gives it:

```bash
episerve scenario-card model-parameters Q4681400746424        # SEIR (default)
episerve scenario-card model-parameters Q4681400746424 sir    # SIR
```

A scenario has already chosen its values, so nothing is suggested or averaged (unlike
[`pathogen-card model-parameters`](pathogen-cards.md#what-a-card-gives-a-model)). Each input is `ready` (a
record of the pinned pathogen card, read at the pinned commit), `ready_manual` (set by hand, with its source; an
"Assumption: ..." is flagged), `invalid` (see `problems`) or `missing`. A record with only a median is used as the
value, with a warning. `derived` holds the rates beta, sigma and gamma once every input has a value.

`start` gives the population, the fraction in each state and `effective_susceptible`, the fraction that can be
infected: those not yet in a state, less the people protected by vaccination or by `population.protection`. A
compartmental model has no protected state; `vaccination` gives the protection as one vaccinated share (`coverage`
and `efficacy`) for a model that simulates a vaccine, and `not_used` names what a model leaves out: age groups,
protection beyond that one share, severity and hospital stay. From Python: `EpiserveClient().get_scenario_model_parameters(qid, "seir")`.

## Pinning a pathogen card

A scenario takes values from one exact version of a pathogen card. `pin` prints what belongs into
`pathogen.card` of the scenario: the QID, the `version` (the latest published one, or `--release 1.0`),
the `commit` of that version and the `sha256` of the card file. A draft scenario may pin a commit of an
unpublished card (`--commit`), but it can be published only with a pin of a published version that is
not withdrawn.

```bash
episerve pathogen-card pin Q8256210769484
```

```json
{
  "qid": "Q8256210769484",
  "commit": "<commit of version 1.1>",
  "version": "1.1",
  "sha256": "<sha256 of pathogen-card.json at that commit>"
}
```

Then name records by id:

```json
"parameters": {
  "reproduction_number": {"type": "record", "record": "ev-0126"},
  "infectious_period": {"type": "manual", "unit": "days", "summary": {"mean": 6.0},
                        "source": "Assumption: the card has no record."}
}
```

## Writing

Write a scenario card when you want to document the assumptions behind a simulation so that others
can check and reuse them. It's easiest to start from an existing card and change what is different in
yours; you need an account with the right `scenario-cards` ([log in](getting-started.md#log-in) first).

1. Download a similar card:

    ```bash
    episerve scenario-card export Q2455992909918 -o card.json
    ```

2. Edit `card.json`: give it a new `scenario.id`, then change the values and their sources.

3. Check it without saving anything:

    ```bash
    episerve scenario-card create card.json --display-name 'Scenario card: ...' --dry-run
    ```

4. Create it with the same command without `--dry-run`. The new card is a draft.

    ```bash
    episerve scenario-card create card.json --display-name 'Scenario card: ...'
    ```

### Other commands

Every change takes `--dry-run`: the server checks it and shows the result, but writes nothing. A change
that would make the card invalid is refused, and nothing is written.

```bash
episerve scenario-card create card.json --display-name 'Scenario card: ...' --dry-run
episerve scenario-card create card.json --display-name 'Scenario card: ...'
episerve scenario-card export Q2455992909918 -o card.json   # prints the version
# edit card.json
episerve scenario-card put Q2455992909918 card.json --base <version> --dry-run
episerve scenario-card update Q2455992909918 '{"description": "..."}'
episerve scenario-card pdf Q2455992909918 report.pdf --title 'Scenario report'   # attach or replace, at most 20 MiB
episerve scenario-card pdf-get Q2455992909918 -o report.pdf
episerve scenario-card pdf-remove Q2455992909918
episerve scenario-card publish Q2455992909918
episerve scenario-card withdraw Q2455992909918 1.0 --reason 'wrong population'
episerve scenario-card history Q2455992909918
```

The server keeps these rules: the QID comes from `scenario.id`, which cannot change; a new card is a
draft; `publish` freezes the card as version 1.0, then 1.1 (or 2.0 with `--major`), and the author
decides, there is no review; a published version never changes, and a later `put` is a draft until you
publish again; `withdraw` marks one version as not to be used, which cannot be undone. The catalog
shows a change within a minute.

### A PDF with the scenario

A card can carry a PDF with a human readable text about the scenario, written elsewhere, for example the report
the scenario comes from. It is stored in the folder of the card and listed in its metadata record, and the
card names it in `scenario.document`; the catalog shows it as a resource and on the Scenario tab. A new PDF
makes the card a draft, and every published version keeps the PDF it had.

The PDF is informal. It is not pinned and nothing checks it against the card, so it can drift away from it:
the author is responsible for keeping the two in step. A run uses the card, not the PDF.

In Python:

```python
from episerve_client import EpiserveClient

client = EpiserveClient(api_url="https://api.episerve.zib.de", doip_url="https://doip.episerve.zib.de")
pin = client.pin_pathogen_card("Q8256210769484")["pin"]
card = client.get_scenario_card("Q2455992909918")
print(card["valid"], card["issues"])

# changes need a token with the right 'scenario-cards'
client.create_scenario_card("Scenario card: ...", scenario, dry_run=True)
stored = client.get_scenario_card_document("Q2455992909918")
client.replace_scenario_card("Q2455992909918", edited, stored["version"], dry_run=True)
client.publish_scenario_card("Q2455992909918")
```
