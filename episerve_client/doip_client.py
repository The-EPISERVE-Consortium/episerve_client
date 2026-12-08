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

    def download(self, qid: str, component_id: str) -> Iterator[bytes]:
        """The bytes of one file; ``component_id`` as :meth:`list_components` prints it (an ``@id`` works too)."""
        path = quote(doip_id(component_id), safe="/")
        with httpx.stream("GET", f"{self._base}/doip/retrieve/{qid}/{path}", timeout=120) as r:
            r.raise_for_status()
            yield from r.iter_bytes(chunk_size=65536)
