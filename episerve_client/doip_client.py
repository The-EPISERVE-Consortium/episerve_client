from typing import Iterator
from urllib.parse import quote

import httpx


def doip_id(at_id: str) -> str:
    """The id DOIP addresses a component by, from its ``@id`` in the record.

    A file below the object has the ``@id`` ``components/<path>`` (id ``<path>``); a file next to the
    record, as in raw datasets and benchmarks, has ``#<file>`` (id ``<file>``: a ``#`` in a URL would
    start its fragment, so DOIP would never see the name).
    """
    at_id = at_id.removeprefix("components/")
    return at_id[1:] if at_id.startswith("#") else at_id


class EpiserveDoipClient:
    def __init__(self, doip_url: str):
        self._base = doip_url.rstrip("/")

    def list_components(self, qid: str) -> list[dict]:
        """The files of an object: ``id`` (what :meth:`download` takes) and ``mediaType``."""
        r = httpx.get(f"{self._base}/doip/retrieve/{qid}", timeout=30)
        r.raise_for_status()
        raw = r.json().get("kernel", {}).get("fdo:hasComponent", [])
        return [{"id": doip_id(comp.get("@id", "")), "mediaType": comp.get("mediaType", "")} for comp in raw]

    def download(self, qid: str, component_id: str, version: str | None = None) -> Iterator[bytes]:
        """The bytes of one file; ``component_id`` as :meth:`list_components` prints it (an ``@id`` works too).

        ``version`` is a lakeFS commit (default: the current file).
        """
        path = quote(doip_id(component_id), safe="/")
        with httpx.stream("GET", f"{self._base}/doip/retrieve/{qid}/{path}",
                          params={"version": version} if version else None, timeout=120) as r:
            r.raise_for_status()
            yield from r.iter_bytes(chunk_size=65536)

    def latest_version(self, qid: str) -> str | None:
        """The newest lakeFS commit that changed the object, or None when the server knows none."""
        r = httpx.get(f"{self._base}/doip/versions/{qid}", params={"limit": 1}, timeout=30)
        r.raise_for_status()
        versions = r.json().get("versions") or []
        return versions[0].get("commit_id") if versions else None

    def pin_pathogen_card(self, qid: str, commit: str | None = None) -> dict:
        """What a scenario card needs to pin a pathogen card: ``{"qid", "commit", "sha256"}``.

        ``commit`` defaults to the newest commit of the card; the SHA-256 is of the bytes of
        ``pathogen-card.json`` at that commit. Also returns the card's ``status`` and ``card_version``
        (not part of the pin).
        """
        import hashlib
        import json

        commit = commit or self.latest_version(qid)
        if not commit:
            raise ValueError(f"no version of {qid} is known")
        content = b"".join(self.download(qid, "pathogen-card.json", version=commit))
        try:
            card = (json.loads(content) or {}).get("card") or {}
        except (ValueError, AttributeError):
            card = {}
        return {"pin": {"qid": qid.upper(), "commit": commit, "sha256": hashlib.sha256(content).hexdigest()},
                "status": card.get("status", "") if isinstance(card, dict) else "",
                "card_version": card.get("card_version", "") if isinstance(card, dict) else ""}
