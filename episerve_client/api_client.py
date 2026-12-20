import re
from datetime import date

import httpx


_SPEC_URL = re.compile(r"/schemas/([a-z0-9-]+)/v[0-9]+\.json$")


def spec_of(document) -> str:
    """The spec a document follows: the one its ``conformsTo`` names (a URL, an object with the URL as
    ``@id``, or a list of them), else ``fdo`` for a metadata record (``@type: DigitalObject``), else
    ``benchmark-definition`` for a definition written before it named its spec
    (``kind: episerve.benchmark-definition``), else ``model-card``."""
    if isinstance(document, dict):
        conforms = document.get("conformsTo")
        for value in conforms if isinstance(conforms, list) else [conforms]:
            url = value.get("@id") if isinstance(value, dict) else value
            match = _SPEC_URL.search(url.strip()) if isinstance(url, str) else None
            if match:
                return match.group(1)
        if document.get("@type") == "DigitalObject":
            return "fdo"
        if document.get("kind") == "episerve.benchmark-definition":
            return "benchmark-definition"
    return "model-card"


class EpiserveApiClient:
    def __init__(self, base_url: str, api_key: str | None = None):
        headers = {}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        self._http = httpx.Client(base_url=base_url.rstrip("/"), headers=headers, timeout=30)

    def health(self) -> dict:
        return self._get("/health")

    def list_datasets(self) -> list[dict]:
        return self._get("/datasets")

    def list_models(self) -> list[dict]:
        return self._get("/models")

    def list_runs(self) -> list[dict]:
        return self._get("/model-runs")

    def get_run(self, run_id: str) -> dict:
        """Status and metadata of one model run, by QID."""
        return self._get(f"/model-runs/{run_id}")

    def get_token(self, username: str, password: str) -> dict:
        r = self._http.post("/auth/token", json={"username": username, "password": password})
        r.raise_for_status()
        return r.json()

    def get_token_status(self) -> dict:
        r = self._http.get("/auth/status")
        r.raise_for_status()
        return r.json()

    def trigger_model_run(self, params: dict, *, dry_run: bool = False) -> dict:
        if dry_run:
            schema = self._get("/openapi.json")
            operation = schema.get("paths", {}).get("/model-runs", {}).get("post", {})
            if not any(p.get("name") == "dry_run" and p.get("in") == "query"
                       for p in operation.get("parameters", []) if isinstance(p, dict)):
                raise ValueError("The connected API does not advertise model-run dry-run support; "
                                 "no request was submitted.")
        options = {"params": {"dry_run": "true"}} if dry_run else {}
        r = self._http.post("/model-runs", json=params, **options)
        r.raise_for_status()
        return r.json()

    def check_model_config(self, model: str, config: dict) -> dict:
        """Check a run config against a model's card (name or QID), without starting a run.

        Returns ``valid`` (None when the card declares no parameters), ``problems`` and ``config``
        with the declared defaults filled in.
        """
        r = self._http.post(f"/models/{model}/check-config", json={"config": config})
        r.raise_for_status()
        return r.json()

    # --- specs (episerve_specs) ---

    def list_schemas(self) -> dict:
        """Every spec, its versions and their schema URLs."""
        return self._get("/schemas")

    def get_schema(self, spec: str, version: str | int) -> dict:
        """The JSON Schema of one spec version."""
        return self._get(f"/schemas/{spec}/v{version}.json")

    def validate(self, document: dict, spec: str | None = None, version: str | int | None = None) -> dict:
        """Validate a document (e.g. a model's model-card.json) against a spec.

        Without ``spec``, the spec is the one the document names in ``conformsTo``, else ``fdo`` for a
        metadata record (``@type: DigitalObject``), else ``model-card`` (see :func:`spec_of`).
        Returns ``valid``, ``spec``, ``version``, ``schema`` and ``issues`` (severity, path, message);
        an invalid document is a normal answer, not an exception.
        """
        params = {"version": str(version)} if version is not None else None
        r = self._http.post(f"/validate/{spec or spec_of(document)}", json=document, params=params)
        r.raise_for_status()
        return r.json()

    # --- pathogen cards ---

    def list_pathogen_cards(self, status: str = "published") -> list[dict]:
        """Pathogen cards: ``published`` (reviewed, the default), ``draft`` or ``all``."""
        return self._get("/pathogen-cards", params={"status": status})

    def get_pathogen_card(self, qid: str, version: str | None = None, release: str | None = None) -> dict:
        """One pathogen card with its document, its published versions (``releases``) and validation result.

        By default the latest published version, before the first one the working state. ``release`` is a
        published version (``"1.1"``) or ``"working"``; ``version`` is a lakeFS commit.
        """
        params = _body({"version": version, "release": release}, drop_none=True)
        return self._get(f"/pathogen-cards/{qid}", params=params or None)

    def list_scenario_cards(self, status: str = "published") -> list[dict]:
        """Scenario cards: ``published`` (the default), ``draft`` or ``all``."""
        return self._get("/scenario-cards", params={"status": status})

    def get_scenario_card(self, qid: str, version: str | None = None, release: str | None = None) -> dict:
        """One scenario card with its document, its published versions (``releases``) and validation result and the check against the
        pathogen card it pins.

        By default the latest published version, before the first one the working state. ``release`` is a
        published version (``"1.1"``) or ``"working"``; ``version`` is a lakeFS commit.
        """
        params = _body({"version": version, "release": release}, drop_none=True)
        return self._get(f"/scenario-cards/{qid}", params=params or None)

    def get_scenario_model_parameters(self, qid: str, formalism: str = "seir", version: str | None = None,
                                      release: str | None = None) -> dict:
        """The inputs of a compartmental model (formalism ``sir``, ``seir``) from a scenario card, and its start.

        Each input is the value the scenario names, a record of the pinned pathogen card or a value set by
        hand: ``status`` ``ready``, ``ready_manual``, ``invalid`` (see ``problems``) or ``missing``; ``derived``
        holds the rates. A record with only a median is used, with a warning. ``start`` gives the population,
        the fraction in each state and the effectively susceptible fraction; ``not_used`` what the model leaves out.
        """
        params = _body({"version": version, "release": release}, drop_none=True)
        return self._get(f"/scenario-cards/{qid}/model-parameters/{formalism}", params=params or None)

    def create_scenario_card(self, display_name: str, card: dict, description: str = "",
                             license: str = "cc-zero", dry_run: bool = False) -> dict:
        """Create a scenario card as a draft; its QID comes from ``scenario-card-<scenario.id>``."""
        body = {"display_name": display_name, "description": description, "license": license, "card": card}
        return self._send("POST", "/scenario-cards", body, _write_params(dry_run))

    def get_scenario_card_document(self, qid: str, version: str | None = None) -> dict:
        """The scenario card and its metadata record as stored, by default at the newest version (for editing)."""
        return self._get(f"/scenario-cards/{qid}/document", params={"version": version} if version else None)

    def replace_scenario_card(self, qid: str, card: dict, base: str, dry_run: bool = False) -> dict:
        """Upload a whole edited scenario card; ``base`` is the version it was read at."""
        return self._send("PUT", f"/scenario-cards/{qid}/document", card, _write_params(dry_run, base))

    def update_scenario_card(self, qid: str, fields: dict, base: str | None = None, dry_run: bool = False) -> dict:
        """Change display_name, description or license of the catalog entry."""
        return self._send("PATCH", f"/scenario-cards/{qid}", fields, _write_params(dry_run, base))

    def publish_scenario_card(self, qid: str, dry_run: bool = False, bump: str = "minor") -> dict:
        """Publish the card as it is now as its next version: 1.0 first, then 1.1 (``minor``) or 2.0 (``major``)."""
        params = {**(_write_params(dry_run) or {}), **({"bump": bump} if bump != "minor" else {})}
        return self._send("POST", f"/scenario-cards/{qid}/publish", None, params or None)

    def withdraw_scenario_card(self, qid: str, version: str, reason: str, dry_run: bool = False) -> dict:
        """Mark one published version (e.g. ``"1.0"``) as not to be used. It stays readable; this cannot be undone."""
        return self._send("POST", f"/scenario-cards/{qid}/withdraw", {"version": version, "reason": reason},
                          _write_params(dry_run))

    def put_scenario_card_pdf(self, qid: str, pdf: bytes, title: str | None = None, base: str | None = None,
                              dry_run: bool = False) -> dict:
        """Attach a PDF to the scenario card (at most 20 MiB), or replace the one there. The PDF is a human
        readable description written elsewhere; it is informal and the author keeps it in step with the card."""
        params = _write_params(dry_run, base)
        if title:
            params["title"] = title
        r = self._http.put(f"/scenario-cards/{qid}/pdf", content=pdf, params=params or None,
                           headers={"Content-Type": "application/pdf"}, timeout=120)
        r.raise_for_status()
        return r.json()

    def delete_scenario_card_pdf(self, qid: str, base: str | None = None, dry_run: bool = False) -> dict:
        """Remove the PDF from the scenario card."""
        return self._send("DELETE", f"/scenario-cards/{qid}/pdf", None, _write_params(dry_run, base))

    def get_scenario_card_pdf(self, qid: str, version: str | None = None) -> bytes:
        """The PDF of the scenario card as bytes (an error if the card has none)."""
        r = self._http.get(f"/scenario-cards/{qid}/pdf", params={"version": version} if version else None, timeout=120)
        r.raise_for_status()
        return r.content

    def get_scenario_card_history(self, qid: str) -> list[dict]:
        """Who changed the scenario card, when and in which version (needs a token)."""
        return self._get(f"/scenario-cards/{qid}/history")

    # --- publications ---

    def list_publications(self, keyword: list[str] | None = None, year: int | None = None,
                          q: str | None = None) -> list[dict]:
        """Publications in the catalog; ``keyword`` ids (see ``list_publication_keywords``) must all match,
        a broader term also finds the publications tagged with a term below it."""
        params = {k: v for k, v in (("keyword", keyword), ("year", year), ("q", q)) if v}
        return self._get("/publications", params=params or None)

    def list_publication_keywords(self) -> list[dict]:
        """The controlled keyword vocabulary: the only values a publication's keywords may hold."""
        return self._get("/publications/keywords")

    def get_publication(self, qid: str, version: str | None = None) -> dict:
        """One publication with its record and validation result; ``version`` is a lakeFS commit."""
        return self._get(f"/publications/{qid}", params={"version": version} if version else None)

    def create_publication(self, publication: dict, keywords: list[str] | None = None, license: str = "cc-zero",
                           dry_run: bool = False) -> dict:
        """Add a publication from a hand-made ``publication`` block (title, authors, year, ...)."""
        body = {"publication": publication, "keywords": keywords or [], "license": license}
        return self._send("POST", "/publications", body, _write_params(dry_run))

    def import_publication(self, doi: str, keywords: list[str] | None = None, license: str = "cc-zero",
                           dry_run: bool = False) -> dict:
        """Add a publication from its DOI: the metadata comes from Crossref."""
        body = {"doi": doi, "keywords": keywords or [], "license": license}
        return self._send("POST", "/publications/import-doi", body, _write_params(dry_run))

    def set_publication_keywords(self, qid: str, keywords: list[str], base: str | None = None,
                                 dry_run: bool = False) -> dict:
        """Replace the keywords of a publication (an empty list removes them)."""
        return self._send("PUT", f"/publications/{qid}/keywords", {"keywords": keywords}, _write_params(dry_run, base))

    def delete_publication(self, qid: str, force: bool = False, dry_run: bool = False) -> dict:
        """Remove a publication; the catalog entry follows with the next sync. Refused (409) while catalog
        entries cite it, unless ``force``. Earlier versions stay in the lakeFS history."""
        params = _write_params(dry_run)
        if force:
            params["force"] = "true"
        return self._send("DELETE", f"/publications/{qid}", None, params)

    def get_publication_document(self, qid: str, version: str | None = None) -> dict:
        """The record and its metadata record as stored, by default at the newest version (for editing)."""
        return self._get(f"/publications/{qid}/document", params={"version": version} if version else None)

    def replace_publication(self, qid: str, record: dict, base: str, dry_run: bool = False) -> dict:
        """Upload a whole edited record; ``base`` is the version it was read at."""
        return self._send("PUT", f"/publications/{qid}/document", record, _write_params(dry_run, base))

    def set_publication_fields(self, qid: str, dry_run: bool = False, **fields) -> dict:
        """Change single fields of the ``publication`` block (e.g. ``abstract="..."``); ``None`` removes a field.

        Reads the record at the newest version, changes the fields and uploads it with that version as the base,
        so a change made by someone else in between is refused (409) and nothing is overwritten.

        Raises:
            ValueError: No field is given, or ``id`` (which never changes) is.
        """
        if not fields:
            raise ValueError("give at least one field to change")
        if "id" in fields:
            raise ValueError("publication.id cannot change")
        stored = self.get_publication_document(qid)
        record = stored["record"]
        publication = dict(record.get("publication") or {})
        for key, value in fields.items():
            if value is None:
                publication.pop(key, None)
            else:
                publication[key] = value
        return self.replace_publication(qid, {**record, "publication": publication}, stored["version"], dry_run=dry_run)

    def get_publication_history(self, qid: str) -> list[dict]:
        """Who changed the publication, when and in which version (needs a token)."""
        return self._get(f"/publications/{qid}/history")

    def get_pathogen_evidence(self, qid: str, parameter: str | None = None, subtype: str | None = None,
                              include_excluded: bool = False, version: str | None = None,
                              age: float | None = None, sex: str | None = None,
                              population: str | None = None, category: str | None = None,
                              release: str | None = None) -> dict:
        """The estimates of a card, each with its source.

        ``subtype="none"`` selects records without a subtype. ``age`` selects records whose age group
        (``context.age_min``/``age_max``) contains it; ``sex`` (female, male) and ``population`` (icu,
        no_icu, ventilated, not_ventilated, died, survived) select records of that group. ``category``
        (transmission, infection_course, clinical_course, severity) selects records of its parameters; the
        answer lists the categories under ``categories``. Excluded and superseded records are left out unless
        asked for. Check ``status`` in the answer: a draft has not been reviewed.
        """
        params = _body({"parameter": parameter, "subtype": subtype, "version": version, "release": release,
                        "age": age, "sex": sex,
                        "population": population, "category": category}, drop_none=True)
        if include_excluded:
            params["include_excluded"] = "true"
        return self._get(f"/pathogen-cards/{qid}/evidence", params=params or None)

    def get_pathogen_card_diff(self, qid: str, from_: str | None = None, to: str | None = None) -> dict:
        """What changed between two versions of a card.

        ``from_`` and ``to`` are published versions (``"1.0"``) or ``"working"`` for the card as it is now.
        Without them: the latest published version against the one before it.
        """
        params = _body({"from": from_, "to": to}, drop_none=True)
        return self._get(f"/pathogen-cards/{qid}/diff", params=params or None)

    def get_pathogen_model_parameters(self, qid: str, formalism: str | None = None, subtype: str | None = None,
                                      version: str | None = None, release: str | None = None) -> dict:
        """The inputs of a compartmental model (formalism ``sir``, ``seir``) from a card.

        Without ``formalism``: each formalism with its inputs and, per subtype, which are ready, missing,
        ambiguous or invalid. With it: per subtype (``subtype`` for one, ``none`` for records without one)
        and input, the candidate records, a ``status``, a ``suggestion`` when exactly one record can be
        used, warnings, and the rates derived from the suggestions (``derived``). Nothing is averaged.
        """
        if formalism is None:
            params = _body({"version": version, "release": release}, drop_none=True)
            return self._get(f"/pathogen-cards/{qid}/model-parameters", params=params or None)
        params = _body({"subtype": subtype, "version": version, "release": release}, drop_none=True)
        return self._get(f"/pathogen-cards/{qid}/model-parameters/{formalism}", params=params or None)

    # --- pathogen cards: writing (needs a token with the right 'pathogen-cards') ---
    # Every write returns qid, version (the new commit), card_version, status, status_changed,
    # changed, valid and issues. dry_run=True writes nothing and also returns the resulting card.

    def get_pathogen_card_document(self, qid: str, version: str | None = None) -> dict:
        """The card and its metadata record as stored, by default at the newest version (for editing)."""
        return self._get(f"/pathogen-cards/{qid}/document", params={"version": version} if version else None)

    def create_pathogen_card(self, name: str, display_name: str, license: str, card: dict,
                             description: str = "", dry_run: bool = False) -> dict:
        """Create a card as a draft; its QID comes from ``name`` (pathogen-card-<pathogen>)."""
        body = {"name": name, "display_name": display_name, "description": description, "license": license,
                "card": card}
        return self._send("POST", "/pathogen-cards", body, _write_params(dry_run))

    def update_pathogen_card(self, qid: str, fields: dict, base: str | None = None, dry_run: bool = False) -> dict:
        """Change pathogen, diseases, notes, display_name, description or license (null clears a field)."""
        return self._send("PATCH", f"/pathogen-cards/{qid}", fields, _write_params(dry_run, base))

    def add_pathogen_card_subtype(self, qid: str, subtype_id: str, name: str, dry_run: bool = False) -> dict:
        return self._send("POST", f"/pathogen-cards/{qid}/subtypes", {"id": subtype_id, "name": name},
                          _write_params(dry_run))

    def rename_pathogen_card_subtype(self, qid: str, subtype_id: str, name: str, dry_run: bool = False) -> dict:
        return self._send("PATCH", f"/pathogen-cards/{qid}/subtypes/{subtype_id}", {"name": name},
                          _write_params(dry_run))

    def remove_pathogen_card_subtype(self, qid: str, subtype_id: str, dry_run: bool = False) -> dict:
        return self._send("DELETE", f"/pathogen-cards/{qid}/subtypes/{subtype_id}", None, _write_params(dry_run))

    def add_pathogen_card_records(self, qid: str, records: dict | list, dry_run: bool = False,
                                  from_publication: str | None = None) -> dict:
        """Add one record or a list; the server numbers them and sets them to unchecked.

        ``from_publication`` (a publication's QID or DOI) makes its doi, year and title the ``source`` of every
        record; the publication must be in the catalog (see ``import_publication``).
        """
        params = _write_params(dry_run)
        if from_publication:
            params["from_publication"] = from_publication
        return self._send("POST", f"/pathogen-cards/{qid}/records", records, params)

    def update_pathogen_card_record(self, qid: str, record_id: str, patch: dict, base: str | None = None,
                                    dry_run: bool = False) -> dict:
        """JSON merge patch of one record (null removes a field); the record becomes unchecked."""
        return self._send("PATCH", f"/pathogen-cards/{qid}/records/{record_id}", patch,
                          _write_params(dry_run, base))

    def exclude_pathogen_card_record(self, qid: str, record_id: str, reason: str, dry_run: bool = False) -> dict:
        return self._send("POST", f"/pathogen-cards/{qid}/records/{record_id}/exclude", {"reason": reason},
                          _write_params(dry_run))

    def supersede_pathogen_card_record(self, qid: str, record_id: str, by: str, dry_run: bool = False) -> dict:
        """Mark a record as replaced by record ``by`` (same estimate from the same data); it is no longer used."""
        return self._send("POST", f"/pathogen-cards/{qid}/records/{record_id}/supersede", {"by": by},
                          _write_params(dry_run))

    def include_pathogen_card_record(self, qid: str, record_id: str, dry_run: bool = False) -> dict:
        return self._send("POST", f"/pathogen-cards/{qid}/records/{record_id}/include", None,
                          _write_params(dry_run))

    def review_pathogen_card_records(self, qid: str, record_ids: list[str], result: str = "checked",
                                     base: str | None = None, dry_run: bool = False) -> dict:
        return self._send("POST", f"/pathogen-cards/{qid}/review", {"records": record_ids, "result": result},
                          _write_params(dry_run, base))

    def publish_pathogen_card(self, qid: str, dry_run: bool = False, bump: str = "minor") -> dict:
        """Publish the card as it is now as its next version: 1.0 first, then 1.1 (``minor``) or 2.0 (``major``)."""
        params = {**(_write_params(dry_run) or {}), **({"bump": bump} if bump != "minor" else {})}
        return self._send("POST", f"/pathogen-cards/{qid}/publish", None, params or None)

    def withdraw_pathogen_card(self, qid: str, version: str, reason: str, dry_run: bool = False) -> dict:
        """Mark one published version (e.g. ``"1.0"``) as not to be used. It stays readable; this cannot be undone."""
        return self._send("POST", f"/pathogen-cards/{qid}/withdraw", {"version": version, "reason": reason},
                          _write_params(dry_run))

    def replace_pathogen_card(self, qid: str, card: dict, base: str, dry_run: bool = False) -> dict:
        """Upload a whole edited card; ``base`` is the version it was read at."""
        return self._send("PUT", f"/pathogen-cards/{qid}/document", card, _write_params(dry_run, base))

    def get_pathogen_card_history(self, qid: str, record: str | None = None) -> list[dict]:
        """Who changed the card (or one record), when and in which version (needs a token)."""
        return self._get(f"/pathogen-cards/{qid}/history", params={"record": record} if record else None)

    # --- benchmarks and leaderboard ---

    def list_benchmarks(self) -> list[dict]:
        """Final benchmarks with their entry counts."""
        return self._get("/benchmarks")

    def list_benchmark_drafts(self) -> list[dict]:
        """Draft benchmarks (needs a token)."""
        return self._get("/benchmarks/drafts")

    def get_benchmark(self, benchmark_id: int | str) -> dict:
        """One benchmark; a draft needs a token."""
        return self._get(f"/benchmarks/{benchmark_id}")

    def create_benchmark(
        self,
        name: str,
        dataset_qid: str,
        target_column: str,
        date_column: str,
        test_start: str | date,
        test_end: str | date,
        *,
        description: str | None = None,
        filter_column: str | None = None,
        filter_value: str | None = None,
        history_start: str | date | None = None,
        history_end: str | date | None = None,
        input_filename: str | None = None,
    ) -> dict:
        """Create a draft benchmark (needs a token). Dates are ``date`` objects or ``YYYY-MM-DD`` strings.

        The draft has a QID and is public at once; its history is permanent.
        """
        body = {
            "name": name, "dataset_qid": dataset_qid, "target_column": target_column,
            "date_column": date_column, "test_start": test_start, "test_end": test_end,
            "description": description, "filter_column": filter_column, "filter_value": filter_value,
            "history_start": history_start, "history_end": history_end, "input_filename": input_filename,
        }
        return self._send("POST", "/benchmarks", _body(body, drop_none=True))

    def update_benchmark(self, benchmark_id: int | str, **fields) -> dict:
        """Change fields of a draft; only the given fields are sent and ``None`` clears an optional one."""
        return self._send("PATCH", f"/benchmarks/{benchmark_id}", _body(fields))

    def check_benchmark(self, benchmark_id: int | str) -> dict:
        """Check a draft against the current data; stores nothing."""
        return self._send("POST", f"/benchmarks/{benchmark_id}/check")

    def finalize_benchmark(self, benchmark_id: int | str) -> dict:
        """Pin the current lakeFS commit and make the draft final.

        Unlike the web designer this does not compare against the commit of an earlier check.
        """
        return self._send("POST", f"/benchmarks/{benchmark_id}/finalize")

    def copy_benchmark(self, benchmark_id: int | str) -> dict:
        """Copy a benchmark as a new draft; the copy is public at once. A private draft cannot be copied (409)."""
        return self._send("POST", f"/benchmarks/{benchmark_id}/copy")

    def publish_benchmark(self, benchmark_id: int | str) -> dict:
        """Make a private draft public (needs a token; only its creator). Permanent; the answer has the draft's ``qid``."""
        return self._send("POST", f"/benchmarks/{benchmark_id}/publish")

    def delete_benchmark(self, benchmark_id: int | str) -> None:
        """Delete a draft (needs a token; its creator or an admin).

        It leaves the catalog; the history of a public draft stays retrievable. A benchmark that was
        ever finalized is not deleted (409).
        """
        self._send("DELETE", f"/benchmarks/{benchmark_id}")

    def retire_benchmark(self, benchmark_id: int | str) -> None:
        """Hide a benchmark from the lists; a public draft is deleted."""
        self._send("POST", f"/benchmarks/{benchmark_id}/retire")

    def get_benchmark_run_spec(self, benchmark_id: int | str) -> dict:
        """Input files, SQL and config suggestion for running a model on a final benchmark."""
        return self._get(f"/benchmarks/{benchmark_id}/run-spec")

    def get_leaderboard(self, benchmark_id: int | str, rank_by: str = "mae", all_runs: bool = False) -> dict:
        """The stored ranking. ``rank_by``: ``mae``, ``rmse``, ``coverage`` or ``interval_score``."""
        return self._get(
            f"/benchmarks/{benchmark_id}/leaderboard", params={"rank_by": rank_by, "all_runs": all_runs}
        )

    def add_benchmark_entry(self, benchmark_id: int | str, run_qid: str) -> dict:
        """Score a finished model run and add it to the leaderboard (needs a token)."""
        return self._send("POST", f"/benchmarks/{benchmark_id}/entries", {"run_qid": run_qid})

    def remove_benchmark_entry(self, benchmark_id: int | str, entry_id: int) -> None:
        """Remove an entry (soft); add the run again to recompute it."""
        self._send("DELETE", f"/benchmarks/{benchmark_id}/entries/{entry_id}")

    def _get(self, path: str, params: dict | None = None):
        r = self._http.get(path, params=params)
        r.raise_for_status()
        return r.json()

    def _send(self, method: str, path: str, body: dict | list | None = None, params: dict | None = None):
        """Send a write request; returns the JSON body, or None for ``204 No Content``."""
        r = self._http.request(method, path, json=body, params=params or None)
        r.raise_for_status()
        return None if r.status_code == 204 else r.json()


def _write_params(dry_run: bool, base: str | None = None) -> dict:
    params = {}
    if dry_run:
        params["dry_run"] = "true"
    if base:
        params["base"] = base
    return params


def _body(fields: dict, drop_none: bool = False) -> dict:
    """JSON body from ``fields``: dates become ISO strings, ``None`` is dropped or kept as null."""
    return {
        key: value.isoformat() if isinstance(value, date) else value
        for key, value in fields.items()
        if not (drop_none and value is None)
    }


def pin_of(card: dict) -> dict | None:
    """The pin of the published version a ``get_pathogen_card`` answer shows, or None if it shows none."""
    if card.get("status") != "published":
        return None
    release = next((r for r in card.get("releases") or [] if r.get("version") == card.get("card_version")), None)
    if release is None:
        return None
    return {"qid": card["qid"].upper(), "commit": release["commit"], "version": release["version"],
            "sha256": release["sha256"]}
