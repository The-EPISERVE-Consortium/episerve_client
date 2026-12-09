# Publications

A publication is bibliographic metadata of a paper (title, authors, year, venue, DOI, abstract)
with keywords from a controlled vocabulary, so that publications on a topic can be found. Only
metadata is stored: there is no PDF and no status. The format is the spec `publication` of
[episerve_specs](https://github.com/The-EPISERVE-Consortium/episerve_specs/blob/main/src/episerve_specs/specs/publication/README.md).

## Reading

```bash
episerve publication keywords                          # the allowed keywords
episerve publication list --keyword forecasting        # a broader term also finds the terms below it
episerve publication list --keyword influenza --keyword nowcasting --year 2024
episerve publication show Q8468264104633               # the record, validated; exits with 1 if invalid
```

## Adding a publication

From a DOI (title, authors, year, venue, type and abstract come from Crossref; PubMed supplies the abstract when Crossref has none, and the whole record when Crossref does not know the DOI):

```bash
episerve publication import-doi 10.1016/S0140-6736(20)30183-5 --keyword sars-cov-2 --keyword epidemiological-parameters
```

From a hand-made file, which holds the `publication` block or a whole record with `keywords`:

```json
{
  "title": "Flu in Berlin: a model",
  "authors": [{"name": "Müller, Eva"}],
  "year": 2019,
  "venue": "Journal of Invented Epidemiology"
}
```

```bash
episerve publication add paper.json --keyword influenza --keyword compartmental-model --dry-run
```

The QID comes from `publication.id`. With a DOI the id is derived from it, so a DOI can be added
once; without one the server derives an id from the first author, the year and the title. Keywords
must be ids of the vocabulary: an unknown one is refused and the error names close matches.
Adding needs a login and the right `publications`. Every change takes `--dry-run`.

## Changing a publication

```bash
episerve publication set-keywords Q8468264104633 influenza forecasting   # replaces the keywords
episerve publication set Q8468264104633 --abstract-file abstract.txt     # add or change the abstract (0.1.29)
episerve publication set Q8468264104633 --abstract "Text ..."            # or give it inline; --remove-abstract removes it
episerve publication export Q8468264104633 -o paper.json                 # any other field: edit, then:
episerve publication put Q8468264104633 paper.json --base <version>
episerve publication history Q8468264104633
```

`put` refuses the change when the publication changed since `--base`. `publication.id` cannot
change.

In Python:

```python
from episerve_client import EpiserveClient

client = EpiserveClient()
client.list_publications(keyword=["forecasting"])
client.import_publication("10.1016/S0140-6736(20)30183-5", ["sars-cov-2"])
```

## Removing a publication

```bash
episerve publication delete Q8468264104633 --dry-run
episerve publication delete Q8468264104633
```

The server deletes the publication from lakeFS in one commit (earlier versions stay in the history), and
the next sync removes its catalog entry. It is refused while catalog entries cite the publication: a
pathogen card cites the papers of its records, and the answer names the entries. Remove those citations
first, or give `--force`; a card that still cites the paper then shows it as "not in the catalog yet".
Adding the DOI again creates the same QID again. Deleting needs a login and the right `publications`.
