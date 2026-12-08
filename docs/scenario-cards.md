# Scenario cards

A scenario card describes the start of a simulation (t₀): the pathogen with its parameter
values, the population and the initial state. A value is either a record of a pathogen card,
pinned to one commit, or set by hand with its source. The format is the spec `scenario-card` of
[episerve_specs](https://github.com/The-EPISERVE-Consortium/episerve_specs/blob/main/src/episerve_specs/specs/scenario_card/README.md).
Runs cannot start from a scenario yet.

## Reading

```bash
episerve list scenario-cards --status all     # published (default), draft or all
episerve scenario-card show Q2455992909918    # the card, validated; exits with 1 if invalid
```

`show` checks the card against the spec and against the pathogen card it pins: that card is read
at the pinned commit, its SHA-256 must match, and each record the scenario names must exist, be
about the parameter it fills and fit the scenario's subtype.

## Pinning a pathogen card

To take values from a pathogen card, put its pin into `pathogen.card` of the scenario:

```bash
episerve pathogen-card pin Q8256210769484
```

```json
{
  "qid": "Q8256210769484",
  "commit": "7eeeb7e4c729e658485c8bf42a2168e1f7ef49135a6f3ed719cefa54aae8bc6b",
  "sha256": "be55ab589676f8dbbf3c37887ef8595b683bd3ff6a0a00b91d7aa9f23823005c"
}
```

The commit is the newest of the card (`--commit` pins another one); the checksum is of
`pathogen-card.json` at that commit, read from the DOIP server. The card's status goes to stderr:
a published scenario should pin a published card. Then name records by id:

```json
"parameters": {
  "reproduction_number": {"type": "record", "record": "ev-0126"},
  "infectious_period": {"type": "manual", "unit": "days", "summary": {"mean": 6.0},
                        "source": "Assumption: the card has no record."}
}
```

## Writing

Scenario cards are written by hand: validate the card with `episerve validate card.json`, then
an administrator uploads it with its metadata record to the lakeFS repository `scenario-cards`.
The catalog shows it within the hour, in the group `type-scenario-card`.

In Python:

```python
from episerve_client import EpiserveClient

client = EpiserveClient(api_url="https://api.episerve.zib.de", doip_url="https://doip.episerve.zib.de")
pin = client.pin_pathogen_card("Q8256210769484")["pin"]
card = client.get_scenario_card("Q2455992909918")
print(card["valid"], card["issues"])
```
