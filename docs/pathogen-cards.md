# Pathogen cards

A pathogen card collects published estimates of epidemiological parameters of one pathogen,
such as the incubation period or the hospitalisation risk. Each estimate is a **record**
(`ev-0001`, `ev-0002`, ...) with its source.

A card is published in **versions**: `1.0`, `1.1`, `2.0`. A published version never changes. Until
the first one the card is a **draft**, and later edits are a draft until you publish again. To cite
a card, give its QID, the version and the commit of that version (`releases` in the output of `show`).

The fields of a card are described in the
[pathogen card spec](https://github.com/The-EPISERVE-Consortium/episerve_specs/blob/main/src/episerve_specs/specs/pathogen_card/README.md).

## Read cards

Reading needs no login.

```bash
episerve list pathogen-cards                     # cards with a published version; --status draft | all
episerve pathogen-card show Q0591625990785       # the card and its validation result
episerve pathogen-card evidence Q0591625990785   # its records
```

`evidence` takes filters:

```bash
episerve pathogen-card evidence Q0591625990785 --parameter serial_interval
episerve pathogen-card evidence Q0591625990785 --subtype none --include-excluded
episerve pathogen-card evidence Q8256210769484 --parameter hospitalisation_risk --age 85
episerve pathogen-card evidence Q8256210769484 --population icu --sex female
episerve pathogen-card evidence Q8256210769484 --category severity
```

`--age 85` selects the records of an age group that contains 85. `--include-excluded` also
lists the records that are not used (excluded or superseded).

Every parameter belongs to one of four categories, which follow the parameter classes of the
WHO grEPI database:

| Category | Parameters |
|---|---|
| `transmission` | reproduction number, offspring distribution, generation time, serial interval, presymptomatic transmission |
| `infection_course` | incubation, latent and infectious period |
| `clinical_course` | delays from onset or notification to hospital, ICU, discharge or death; length of stay in hospital and ICU; duration of ventilation |
| `severity` | risks: hospitalisation, ICU, ventilation and fatality |

The output of `evidence` lists them under `categories`. `show` and `evidence` take
`--release 1.0` to read a published version, `--release working` for the card as it is now, or
`--commit <commit>` for an exact commit.

## What changed between two versions

```bash
episerve pathogen-card diff Q8439371268118              # the latest published version against the one before
episerve pathogen-card diff Q8439371268118 1.0 1.1      # two named versions
episerve pathogen-card diff Q8439371268118 1.1 working  # what the next version would change
```

The output lists the records that were added, excluded, superseded, included again or changed,
with old and new values, and changes to the notes. `--json` prints the answer of the API.

## What a card gives a model

A compartmental model needs a few numbers from a card. `model-parameters` shows which records
can supply them:

```bash
episerve pathogen-card model-parameters Q8256210769484                       # overview
episerve pathogen-card model-parameters Q8256210769484 seir --subtype delta  # one formalism
```

| Formalism | Inputs (means) | Rates |
|---|---|---|
| `sir` | R0 (basic reproduction number), infectious period | β = R0 / D_I, γ = 1 / D_I |
| `seir` | R0, latent period, infectious period | β, σ = 1 / D_E, γ |

The overview lists, per formalism and subtype, which inputs are `ready`, `missing`,
`ambiguous` (several records could be used) or `invalid` (records exist, but none can be used).
With a formalism, each input lists its candidate records with their `problems` and `warnings`,
the `suggestion` when exactly one record can be used, and `derived` holds the rates from the
suggestions (`null` while an input is missing).

The rules: only records in use and of the subtype asked for; only means, never medians; R0 only
from a record with `reproduction_type: basic`; nothing is averaged. The answer is computed from
the card on every call; `rules` names the version of these rules.

## Change cards

Changing a card needs a [login](getting-started.md#log-in) whose account has the right
`pathogen-cards`.

You say what changes; the server does the rest. On every change it:

- gives new records the next free id (ids are never reused);
- sets new and changed records to `unchecked`;
- sets the card to `draft`: what you changed is not a published version yet. The published versions
  stay as they are, and `card_version` changes only when you publish;
- validates the card and refuses a change that would make it invalid;
- saves the change as a new commit with your name.

!!! tip "Always try a change first"
    Every change takes `--dry-run`: the server applies and validates it but writes nothing.
    Add `--show-card` to see the resulting card.

Every change prints `version` (the new version), `card_version`, `status`, `status_changed`
(for example `published -> draft`), `changed` (the ids touched), `valid`, `issues` and
`other_warnings`. `issues` lists all errors and the warnings of the card itself and of the
records the change touched; `other_warnings` counts the warnings of the other records.

### Records

```bash
Q=Q8256210769484
episerve pathogen-card add-record $Q records.json --dry-run       # one record or a list
episerve pathogen-card add-record $Q records.json
episerve pathogen-card add-record $Q records.json --from-publication 10.1503/cmaj.091807   # source from the catalog
episerve pathogen-card update-record $Q ev-0042 '{"notes": "Table 2, row 3."}'
episerve pathogen-card exclude $Q ev-0042 --reason "pooled over A and B"
episerve pathogen-card supersede $Q ev-0012 --by ev-0140          # ev-0140 reports the same data
episerve pathogen-card include $Q ev-0042                         # use it again; becomes unchecked
```

- In `add-record`, leave out `id` and `review`; the server sets them. Declare a new subtype
  first with `add-subtype`.
- With `--from-publication <QID or DOI>` the `source` of every record (doi, year, title) is taken from a
  publication in the catalog and replaces any source in the file. Import the paper first
  (`episerve publication import-doi <DOI>`); the command refuses a paper that is not there. The card then
  cites the paper: it shows in the card's "Publications" tab and the paper lists the card under "Cited by"
  (updated a few minutes after the change by the citations sync). For a source that is not a paper, give `source` by hand.
- `update-record` takes a JSON merge patch: the fields given replace the record's, objects are
  merged, and `null` removes a field.
- Records are never deleted, because model runs refer to them by id. `exclude` keeps a record
  on the card with the reason, but it is not used.
- `supersede` is for repeats: a record that reports the same estimate from the same data as
  another one, e.g. a preprint and its journal paper, an interim and a final report, or a
  database import and a manual copy of the same paper. The record stays on the card with
  `superseded_by` and its review mark, but is no longer used. An older estimate is not a
  repeat just because a newer one exists: estimates of other variants, countries or periods
  stay in use.
- The server warns (in `issues`) when a new record probably repeats an earlier one: the same
  value for the same parameter, subtype and group of people, from the same source or from data
  of the same country and time. Decide with `supersede`, `exclude`, or, for estimates that only
  share data, the same `data_group`.

### Review and publish

```bash
episerve pathogen-card review $Q ev-0136 ev-0137                  # checked against the source
episerve pathogen-card review $Q ev-0136 --unchecked              # take the mark back
episerve pathogen-card publish $Q
episerve pathogen-card publish $Q --major                         # 2.0 instead of the next 1.x
episerve pathogen-card withdraw $Q 1.0 --reason "error in ev-0042" # version 1.0 must not be used
```

Mark a record as checked only after comparing it with its source: value, unit, parameter,
subtype, location, dates and sample size. `publish` is refused while a record in use (neither
excluded nor superseded) is unchecked; the message names those records.

### The card itself

```bash
episerve pathogen-card update $Q '{"notes": "..."}'
episerve pathogen-card add-subtype $Q xbb "Omicron XBB"
episerve pathogen-card rename-subtype $Q xbb "Omicron XBB.1.5"    # the id stays
episerve pathogen-card remove-subtype $Q xbb                      # only if no record uses it
```

`update` changes `pathogen`, `diseases` and `notes` of the card, and `display_name`,
`description` and `license` of its catalog entry; `null` removes a field.

### History

```bash
episerve pathogen-card history $Q             # who changed what, when, in which version
episerve pathogen-card history $Q ev-0042     # only the changes of one record
```

## A new card

```bash
episerve pathogen-card create card.json --name pathogen-card-measles \
  --display-name "Pathogen card: Measles" --license cc-by --description "..." --dry-run
```

`card.json` holds `pathogen`, `diseases`, `subtypes`, `records` and `notes`; start from the
example `invented-pathogen.json` in
[episerve_specs](https://github.com/The-EPISERVE-Consortium/episerve_specs/tree/main/src/episerve_specs/specs/pathogen_card).
The server sets the status (`draft`), the record ids and the catalog
entry. The QID comes from `--name`, which can never change. If a card with that name exists,
`create` answers `HTTP 409`.

## Edit a whole card in a file

For many changes at once, download the card, edit it, and upload it:

```bash
episerve pathogen-card export $Q -o card.json          # prints the version it was read at
# edit card.json
episerve pathogen-card put $Q card.json --base <version> --dry-run
episerve pathogen-card put $Q card.json --base <version>
```

The server compares the file with the stored card record by record:

- a record without an `id` is new;
- a changed record becomes unchecked;
- a record missing from the file is refused: exclude it instead;
- `review`, `card` (status and version) and `conformsTo` in the file are ignored.

If someone changed the card after `<version>`, `put` is refused with `HTTP 409`. Export it
again and redo the edit.

## When a change is refused

| Answer | Meaning |
|---|---|
| `HTTP 401` | no token, or it has expired: log in again |
| `HTTP 403` | your account lacks the right `pathogen-cards` |
| `HTTP 404` | no such card, record or subtype |
| `HTTP 409` | the card changed since `--base`, a card with that name exists, or the platform's storage holds uncommitted changes (tell an administrator) |
| `HTTP 422` | the change is not allowed or would make the card invalid; the message says why. Nothing was written |
