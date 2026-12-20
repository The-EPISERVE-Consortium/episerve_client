from .api_client import EpiserveApiClient
from episerve_client.api_client import pin_of
from .ckan_client import EpisserveCkanClient
from .doip_client import EpiserveDoipClient
from .version import __version__


class EpiserveClient:
    """Unified client for the EPISERVE platform.

    Wraps the API server, CKAN catalog, and DOIP server into a single object.

    Example::

        from episerve_client import EpiserveClient
        client = EpiserveClient()
        print(client.list_runs())
        print(client.item_show("Q1748526042817"))
        client.item_download("Q1748526042817", "output/predictions.tsv", "predictions.tsv")
    """

    def __init__(
        self,
        api_url: str = "https://your-api-server",
        ckan_url: str = "https://your-ckan-server",
        doip_url: str = "https://your-doip-server",
        api_key: str | None = None,
    ):
        self.api = EpiserveApiClient(api_url, api_key)
        self.ckan = EpisserveCkanClient(ckan_url)
        self.doip = EpiserveDoipClient(doip_url)

    # --- API server ---

    def health(self) -> dict:
        return self.api.health()

    def list_datasets(self) -> list[dict]:
        return self.api.list_datasets()

    def list_models(self) -> list[dict]:
        return self.api.list_models()

    def list_runs(self) -> list[dict]:
        return self.api.list_runs()

    def get_run(self, run_id: str) -> dict:
        return self.api.get_run(run_id)

    def trigger_model_run(self, params: dict, *, dry_run: bool = False) -> dict:
        if dry_run:
            return self.api.trigger_model_run(params, dry_run=True)
        return self.api.trigger_model_run(params)

    def check_model_config(self, model: str, config: dict) -> dict:
        return self.api.check_model_config(model, config)

    def list_schemas(self) -> dict:
        return self.api.list_schemas()

    def get_schema(self, spec: str, version: str | int) -> dict:
        return self.api.get_schema(spec, version)

    def validate(self, document: dict, spec: str | None = None, version: str | int | None = None) -> dict:
        """Validate a document against a spec; without ``spec``, the one it names in ``conformsTo``,
        else ``fdo`` for a metadata record, else ``model-card``."""
        return self.api.validate(document, spec, version)

    def get_token(self, username: str, password: str) -> dict:
        return self.api.get_token(username, password)

    def get_token_status(self) -> dict:
        return self.api.get_token_status()

    # --- pathogen cards ---

    def list_pathogen_cards(self, status: str = "published") -> list[dict]:
        return self.api.list_pathogen_cards(status)

    def get_pathogen_card(self, qid: str, version: str | None = None, release: str | None = None) -> dict:
        return self.api.get_pathogen_card(qid, version, release)

    def get_pathogen_evidence(self, qid: str, **filters) -> dict:
        return self.api.get_pathogen_evidence(qid, **filters)

    def get_pathogen_card_diff(self, qid: str, from_: str | None = None, to: str | None = None) -> dict:
        return self.api.get_pathogen_card_diff(qid, from_, to)

    def get_pathogen_model_parameters(self, qid: str, formalism: str | None = None, **kwargs) -> dict:
        return self.api.get_pathogen_model_parameters(qid, formalism, **kwargs)

    def pin_pathogen_card(self, qid: str, commit: str | None = None, release: str | None = None) -> dict:
        """What a scenario card needs to pin a pathogen card, under ``pin``.

        Without ``commit``: the latest published version of the card, or the one named by ``release``. A card
        that was never published is pinned at its newest commit, without a version; such a scenario cannot be
        published.
        """
        if commit:
            return self.doip.pin_pathogen_card(qid, commit)
        card = self.api.get_pathogen_card(qid, release=release)
        pin = pin_of(card)
        if pin:
            return {"pin": pin, "status": "published", "card_version": pin["version"]}
        if release:
            raise ValueError(f"version {release} of {qid} is {card.get('status') or 'not published'}; it cannot be pinned")
        return self.doip.pin_pathogen_card(qid)

    # --- scenario cards ---

    def list_scenario_cards(self, status: str = "published") -> list[dict]:
        return self.api.list_scenario_cards(status)

    def get_scenario_card(self, qid: str, version: str | None = None, release: str | None = None) -> dict:
        return self.api.get_scenario_card(qid, version, release)

    def get_scenario_model_parameters(self, qid: str, formalism: str = "seir", **kwargs) -> dict:
        return self.api.get_scenario_model_parameters(qid, formalism, **kwargs)

    # writing scenario cards: see EpiserveApiClient for the arguments

    def create_scenario_card(self, *args, **kwargs):
        return self.api.create_scenario_card(*args, **kwargs)

    def get_scenario_card_document(self, *args, **kwargs):
        return self.api.get_scenario_card_document(*args, **kwargs)

    def replace_scenario_card(self, *args, **kwargs):
        return self.api.replace_scenario_card(*args, **kwargs)

    def update_scenario_card(self, *args, **kwargs):
        return self.api.update_scenario_card(*args, **kwargs)

    def publish_scenario_card(self, *args, **kwargs):
        return self.api.publish_scenario_card(*args, **kwargs)

    def withdraw_scenario_card(self, *args, **kwargs):
        return self.api.withdraw_scenario_card(*args, **kwargs)

    def put_scenario_card_pdf(self, *args, **kwargs):
        return self.api.put_scenario_card_pdf(*args, **kwargs)

    def delete_scenario_card_pdf(self, *args, **kwargs):
        return self.api.delete_scenario_card_pdf(*args, **kwargs)

    def get_scenario_card_pdf(self, *args, **kwargs):
        return self.api.get_scenario_card_pdf(*args, **kwargs)

    def get_scenario_card_history(self, *args, **kwargs):
        return self.api.get_scenario_card_history(*args, **kwargs)

    # --- publications ---

    def list_publications(self, *args, **kwargs):
        return self.api.list_publications(*args, **kwargs)

    def list_publication_keywords(self):
        return self.api.list_publication_keywords()

    def get_publication(self, qid: str, version: str | None = None) -> dict:
        return self.api.get_publication(qid, version)

    # writing publications: see EpiserveApiClient for the arguments
    def create_publication(self, *args, **kwargs):
        return self.api.create_publication(*args, **kwargs)

    def import_publication(self, *args, **kwargs):
        return self.api.import_publication(*args, **kwargs)

    def set_publication_fields(self, *args, **kwargs):
        return self.api.set_publication_fields(*args, **kwargs)

    def set_publication_keywords(self, *args, **kwargs):
        return self.api.set_publication_keywords(*args, **kwargs)

    def get_publication_document(self, *args, **kwargs):
        return self.api.get_publication_document(*args, **kwargs)

    def replace_publication(self, *args, **kwargs):
        return self.api.replace_publication(*args, **kwargs)

    def delete_publication(self, *args, **kwargs):
        return self.api.delete_publication(*args, **kwargs)

    def get_publication_history(self, *args, **kwargs):
        return self.api.get_publication_history(*args, **kwargs)

    # writing pathogen cards: see EpiserveApiClient for the arguments
    def get_pathogen_card_document(self, *args, **kwargs):
        return self.api.get_pathogen_card_document(*args, **kwargs)

    def create_pathogen_card(self, *args, **kwargs):
        return self.api.create_pathogen_card(*args, **kwargs)

    def update_pathogen_card(self, *args, **kwargs):
        return self.api.update_pathogen_card(*args, **kwargs)

    def add_pathogen_card_subtype(self, *args, **kwargs):
        return self.api.add_pathogen_card_subtype(*args, **kwargs)

    def rename_pathogen_card_subtype(self, *args, **kwargs):
        return self.api.rename_pathogen_card_subtype(*args, **kwargs)

    def remove_pathogen_card_subtype(self, *args, **kwargs):
        return self.api.remove_pathogen_card_subtype(*args, **kwargs)

    def add_pathogen_card_records(self, *args, **kwargs):
        return self.api.add_pathogen_card_records(*args, **kwargs)

    def update_pathogen_card_record(self, *args, **kwargs):
        return self.api.update_pathogen_card_record(*args, **kwargs)

    def exclude_pathogen_card_record(self, *args, **kwargs):
        return self.api.exclude_pathogen_card_record(*args, **kwargs)

    def supersede_pathogen_card_record(self, *args, **kwargs):
        return self.api.supersede_pathogen_card_record(*args, **kwargs)

    def include_pathogen_card_record(self, *args, **kwargs):
        return self.api.include_pathogen_card_record(*args, **kwargs)

    def review_pathogen_card_records(self, *args, **kwargs):
        return self.api.review_pathogen_card_records(*args, **kwargs)

    def publish_pathogen_card(self, *args, **kwargs):
        return self.api.publish_pathogen_card(*args, **kwargs)

    def withdraw_pathogen_card(self, *args, **kwargs):
        return self.api.withdraw_pathogen_card(*args, **kwargs)

    def replace_pathogen_card(self, *args, **kwargs):
        return self.api.replace_pathogen_card(*args, **kwargs)

    def get_pathogen_card_history(self, *args, **kwargs):
        return self.api.get_pathogen_card_history(*args, **kwargs)

    # --- benchmarks and leaderboard ---

    def list_benchmarks(self) -> list[dict]:
        return self.api.list_benchmarks()

    def list_benchmark_drafts(self) -> list[dict]:
        return self.api.list_benchmark_drafts()

    def get_benchmark(self, benchmark_id: int | str) -> dict:
        return self.api.get_benchmark(benchmark_id)

    def create_benchmark(self, *args, **kwargs) -> dict:
        return self.api.create_benchmark(*args, **kwargs)

    def update_benchmark(self, benchmark_id: int | str, **fields) -> dict:
        return self.api.update_benchmark(benchmark_id, **fields)

    def check_benchmark(self, benchmark_id: int | str) -> dict:
        return self.api.check_benchmark(benchmark_id)

    def finalize_benchmark(self, benchmark_id: int | str) -> dict:
        return self.api.finalize_benchmark(benchmark_id)

    def copy_benchmark(self, benchmark_id: int | str) -> dict:
        return self.api.copy_benchmark(benchmark_id)

    def publish_benchmark(self, benchmark_id: int | str) -> dict:
        return self.api.publish_benchmark(benchmark_id)

    def delete_benchmark(self, benchmark_id: int | str) -> None:
        self.api.delete_benchmark(benchmark_id)

    def retire_benchmark(self, benchmark_id: int | str) -> None:
        self.api.retire_benchmark(benchmark_id)

    def get_benchmark_run_spec(self, benchmark_id: int | str) -> dict:
        return self.api.get_benchmark_run_spec(benchmark_id)

    def get_leaderboard(self, benchmark_id: int | str, rank_by: str = "mae", all_runs: bool = False) -> dict:
        return self.api.get_leaderboard(benchmark_id, rank_by, all_runs)

    def add_benchmark_entry(self, benchmark_id: int | str, run_qid: str) -> dict:
        return self.api.add_benchmark_entry(benchmark_id, run_qid)

    def remove_benchmark_entry(self, benchmark_id: int | str, entry_id: int) -> None:
        self.api.remove_benchmark_entry(benchmark_id, entry_id)

    # --- CKAN ---

    def item_show(self, qid: str) -> dict:
        return self.ckan.show(qid)

    # --- DOIP ---

    def item_list_components(self, qid: str) -> list[dict]:
        return self.doip.list_components(qid)

    def item_download(self, qid: str, component_id: str, output_path: str | None = None) -> None:
        chunks = self.doip.download(qid, component_id)
        if output_path:
            with open(output_path, "wb") as f:
                for chunk in chunks:
                    f.write(chunk)
        else:
            import sys
            for chunk in chunks:
                sys.stdout.buffer.write(chunk)


__all__ = ["__version__", "EpiserveClient", "EpiserveApiClient", "EpisserveCkanClient", "EpiserveDoipClient"]
