"""``episerve run write-config``: prepare the JSON request that ``episerve run start`` submits.

Nothing here starts a run or changes the platform. The pieces (parsing the options, building the
request, validating, writing the file, the prompts) are separate functions so they can be tested
with mocked clients; ``cmd_run_write_config`` in ``main.py`` wires them to the real clients.
"""

import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import quote

import httpx

DEFAULT_INPUT_NAME = "input.parquet"
_SCHEMES = ("lakefs://", "http://", "https://")


class WriteConfigError(Exception):
    """A problem the user can fix; the message is printed and the exit code is 1."""


# --- options -------------------------------------------------------------------------------------

RESERVED_NAMES = {"config.json"}


def check_file_name(name: str, what: str = "--input") -> None:
    """The name an input gets in the model's input folder, which also holds the model's config.json."""
    if not name or name in (".", "..") or "/" in name or "\\" in name or "=" in name or "\0" in name:
        raise WriteConfigError(f"{what}: '{name}' is not a plain file name")
    if name.lower() in RESERVED_NAMES:
        raise WriteConfigError(f"{what}: '{name}' is reserved: the model's own settings are stored under that "
                               "name in the same folder, so an input must not use it")


def parse_input_option(raw: str) -> tuple[str, str]:
    """``<file name>=<URI>`` -> (file name, URI). The name is everything before the first ``=``."""
    name, sep, uri = raw.partition("=")
    if not sep or not name:
        raise WriteConfigError(f"--input '{raw}': expected <file name>=<URI>, e.g. input.parquet=https://...")
    check_file_name(name, f"--input '{raw[:60]}'")
    check_uri(uri, f"--input '{raw[:60]}'")
    return name, uri


_VERSION = re.compile(r"[0-9a-f]{7,64}")
_QID = re.compile(r"Q[0-9]+")
_DIGEST = re.compile(r"sha256:[0-9a-f]{64}")


def _split_query(uri: str, what: str) -> tuple[str, str | None]:
    """The address without its query, and the commit of ``?version=<commit>``. That is the only query the
    model runner understands; any other query would end up inside the file path it looks up."""
    base, sep, query = uri.partition("?")
    if not sep:
        return base, None
    if not query.startswith("version=") or not _VERSION.fullmatch(query[len("version="):]):
        raise WriteConfigError(f"{what}: the only supported query is ?version=<commit> (7 to 64 lowercase hex digits; commit ids are case-sensitive), "
                               f"not '?{query[:40]}'")
    return base, query[len("version="):]


def _check_path(parts: list[str], what: str, label: str) -> None:
    if not parts or any(not p or p in (".", "..") for p in parts):
        raise WriteConfigError(f"{what}: the {label} is missing or has an empty or relative part")
    if any("#" in p or any(c.isspace() or ord(c) < 32 for c in p) for p in parts):
        raise WriteConfigError(f"{what}: the {label} contains '#', spaces or control characters")


def check_uri(uri: str, what: str = "input") -> None:
    """Accept the two forms the first version supports and check what the runner will need from them.

    * ``lakefs://<repo>/<branch>/<path>`` with an optional ``?version=<commit>``
    * ``http(s)://<host>/doip/retrieve/<QID>/<file path>`` with an optional ``?version=<commit>``
      (the runner uses the file path as written, so it may not contain ``%`` either)
    """
    if uri.startswith("lakefs://"):
        base, _ = _split_query(uri, what)
        parts = base[len("lakefs://"):].split("/")
        if len(parts) < 3:
            raise WriteConfigError(f"{what}: a lakefs:// URI needs the form lakefs://<repo>/<branch>/<path>")
        _check_path(parts[:2], what, "repository and branch")
        _check_path(parts[2:], what, "file path")
    elif uri.startswith(("http://", "https://")):
        base, _ = _split_query(uri, what)
        # the runner matches ".*/doip/retrieve/<id>/<path>", so the last "/doip/retrieve/" splits the address
        head, marker, rest = base.rpartition("/doip/retrieve/")
        host = head.partition("://")[2].partition("/")[0]
        if not host or not marker:
            raise WriteConfigError(f"{what}: only DOIP retrieve URLs (…/doip/retrieve/<QID>/<file>) and "
                                   "lakefs:// URIs are supported")
        tail = rest.split("/")
        if not _QID.fullmatch(tail[0]):
            raise WriteConfigError(f"{what}: the object id after /doip/retrieve/ must be a QID in capital letters, like Q1792274309877 (the runner builds its storage path from the id as written)")
        _check_path(tail[1:], what, "file name")
        if "%" in "/".join(tail[1:]):
            raise WriteConfigError(
                f"{what}: the address contains an encoded character (%). The model runner uses the file path of a "
                "DOIP address as written, without decoding it, so such a file would be looked up under another "
                "name. Only plain file names work")
    else:
        raise WriteConfigError(f"{what}: '{uri}' is neither a DOIP retrieve URL nor a lakefs:// URI")


def platform_doip_hosts(*catalogs: list[dict]) -> set[str]:
    """The DOIP hosts the platform itself advertises: the host of ``doip_url`` in its dataset and model
    records. The API server that starts the run is the one that lists them, so this, and not the
    client's own ``--doip-url`` setting, says which DOIP server belongs to the platform."""
    from urllib.parse import urlsplit

    return {urlsplit(item["doip_url"]).netloc.lower() for catalog in catalogs for item in catalog
            if isinstance(item, dict) and item.get("doip_url")}


def check_hosts(input_files: list[list[str]], platform_hosts: set[str], *, allow_unverified: bool = False) -> list[str]:
    """Refuse a DOIP address on a host the platform does not advertise; returns notes to show.

    The model runner reads a DOIP address by its QID and file name from the platform's own storage and
    ignores the host. An address on another host would be read, at run time, as a different file than
    the one the address names. The client cannot see the runner's storage; the platform's advertised
    host is the only evidence it has that an address belongs to it.
    """
    from urllib.parse import urlsplit

    notes = []
    http_inputs = [(uri, name) for uri, name in input_files if uri.startswith(("http://", "https://"))]
    for uri, name in http_inputs:
        host = urlsplit(uri).netloc.lower()
        if platform_hosts and host not in platform_hosts:
            raise WriteConfigError(
                f"input '{name}' is on {host}, but the platform lists its datasets on "
                f"{', '.join(sorted(platform_hosts))}. The model runner ignores the host of an address and reads "
                "the QID and file from the platform's own storage, so an address on another host could be a "
                "different file than the one it names")
    if http_inputs:
        if not platform_hosts:
            if not allow_unverified:
                raise WriteConfigError(
                    "the platform lists no DOIP host, so it cannot be established that the DOIP addresses of the "
                    "inputs belong to the platform (the runner ignores the host and reads its own storage). "
                    "Use a lakefs:// input, or pass --allow-unverified-host if you know the addresses are right")
            notes.append("the input addresses were NOT checked against the platform's DOIP host "
                         "(--allow-unverified-host)")
        notes.append("the model runner reads DOIP inputs by QID and file name from the platform's own storage; "
                     "the host in the address is not used")
    return notes


def parse_inputs(options: list[str]) -> list[list[str]]:
    """The ``input_data_files`` of the request: [[URI, file name], ...] in the order given."""
    files, seen = [], set()
    for raw in options:
        name, uri = parse_input_option(raw)
        if name in seen:
            raise WriteConfigError(f"--input: the file name '{name}' is used twice")
        seen.add(name)
        files.append([uri, name])
    return files


def parse_sql_options(options: list[str], input_files: list[list[str]]) -> list[str] | None:
    """The ``data_transformation_sql`` list, parallel to the inputs.

    ``""`` stands for no query. Trailing empty entries are left out, and None is returned when no
    input has a query, so that the request then has no such field.
    """
    names = [name for _, name in input_files]
    queries: dict[str, str] = {}
    for raw in options:
        name, sep, query = raw.partition("=")
        if not sep or not name or not query.strip():
            raise WriteConfigError(f"--sql '{raw[:40]}': expected <file name>=<query>")
        if name not in names:
            raise WriteConfigError(f"--sql: '{name}' matches no --input (inputs: {', '.join(names) or 'none'})")
        if name in queries:
            raise WriteConfigError(f"--sql: two queries for '{name}'")
        queries[name] = query
    return trim_sql([queries.get(name, "") for name in names])


def trim_sql(queries: list[str]) -> list[str] | None:
    while queries and not queries[-1]:
        queries = queries[:-1]
    return queries or None


# --- model and spec ------------------------------------------------------------------------------

def resolve_model(models: list[dict], ref: str) -> dict:
    """The catalog model named by QID or by name (case does not matter)."""
    wanted = ref.strip().lower()
    hits = [m for m in models if wanted in (str(m.get("qid", "")).lower(), str(m.get("name", "")).lower())]
    if not hits:
        raise WriteConfigError(f"no model '{ref}'; 'episerve list models' shows the registered ones")
    if len(hits) > 1:
        raise WriteConfigError(f"'{ref}' names {len(hits)} models; use the QID: "
                               + ", ".join(str(m.get("qid") or m.get("name")) for m in hits))
    model = hits[0]
    if not model.get("docker_image"):
        raise WriteConfigError(f"the catalog record of '{ref}' has no container image")
    return model


def read_spec(spec: object) -> dict:
    """Check a ``benchmark run-spec`` document before it is used."""
    if not isinstance(spec, dict):
        raise WriteConfigError("--from-spec: the document is not a JSON object")
    files = spec.get("input_data_files")
    if (not isinstance(files, list) or not files
            or not all(isinstance(f, list) and len(f) == 2 and all(isinstance(x, str) and x for x in f)
                       for f in files)):
        raise WriteConfigError("--from-spec: 'input_data_files' must be a list of [URI, file name] pairs")
    seen = set()
    for uri, name in files:
        check_uri(uri, "--from-spec input")
        check_file_name(name, "--from-spec input")
        if name in seen:
            raise WriteConfigError(f"--from-spec: the file name '{name}' is used by two inputs; the second would "
                                   "overwrite the first in the model's input folder")
        seen.add(name)
    sql = spec.get("data_transformation_sql", [])
    if not isinstance(sql, list) or not all(isinstance(q, str) for q in sql) or len(sql) > len(files):
        raise WriteConfigError("--from-spec: 'data_transformation_sql' must be a list of strings, "
                               "one per input at most")
    config = spec.get("config", {})
    if not isinstance(config, dict):
        raise WriteConfigError("--from-spec: 'config' must be a JSON object")
    return {"input_data_files": files, "data_transformation_sql": sql, "config": config}


def merge_config(spec_config: dict, user_config: dict) -> dict:
    """The spec's values plus the user's; a user value that differs from the spec's is a conflict."""
    for key, value in user_config.items():
        if key in spec_config and spec_config[key] != value:
            raise WriteConfigError(
                f"--config sets {key}={json.dumps(value)}, but the spec fixes {key}={json.dumps(spec_config[key])}. "
                "Remove it from --config, or make a benchmark with the value you want")
    return {**spec_config, **user_config}


def check_digest(digest: str) -> None:
    """``POST /model-runs`` accepts ``sha256:`` and 64 lowercase hex digits and refuses anything else."""
    if not _DIGEST.fullmatch(digest):
        raise WriteConfigError(f"--model-digest '{digest[:30]}': expected sha256: followed by 64 lowercase "
                               "hexadecimal digits")


def build_request(model: dict, input_files: list[list[str]], sql: list[str] | None, config: dict, *,
                  model_tag: str | None = None, model_digest: str | None = None) -> dict:
    """The body ``episerve run start`` sends: the fields of ``POST /model-runs``."""
    request = {
        "model_image": model["docker_image"],
        "model_tag": model_tag or model.get("docker_tag") or "latest",
        "input_data_files": input_files,
        "config": config,
    }
    if model_digest:
        request["model_digest"] = model_digest
    if sql:
        request["data_transformation_sql"] = sql
    return request


# --- validation ----------------------------------------------------------------------------------

def check_config(api, model: dict, config: dict) -> tuple[list[str], bool]:
    """Check ``config`` against the model card; returns (warnings to show, whether it was checked).

    Raises WriteConfigError for an invalid config or a failed check. ``valid: null`` (the card
    declares no parameters) is not a success: the file may be written, with a warning.
    """
    ref = model.get("qid") or model.get("name")
    try:
        result = api.check_model_config(ref, config)
    except httpx.HTTPStatusError as exc:
        raise WriteConfigError(f"the platform could not check the config (HTTP {exc.response.status_code})") from exc
    except httpx.HTTPError as exc:
        raise WriteConfigError(f"the platform could not check the config: {exc}") from exc
    valid = result.get("valid")
    if valid is False:
        raise WriteConfigError("the config does not match the model card:\n  - "
                               + "\n  - ".join(result.get("problems") or ["(no detail)"]))
    if valid is None:
        return ["the model card declares no parameters, so the config was NOT checked"], False
    return [], True


# --- output --------------------------------------------------------------------------------------

def write_request(request: dict, output: str, *, force: bool = False) -> None:
    """Write the request as JSON to ``output`` (``-`` is stdout), never half a file."""
    text = json.dumps(request, indent=2) + "\n"
    if output == "-":
        sys.stdout.write(text)
        return
    path = Path(output)
    if path.exists() and not force:
        raise WriteConfigError(f"{output} exists; pass --force to overwrite it")
    if path.is_dir():
        raise WriteConfigError(f"{output} is a directory")
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(text)
        os.replace(tmp, path)
    except OSError as exc:
        tmp.unlink(missing_ok=True)
        raise WriteConfigError(f"cannot write {output}: {exc}") from exc


def is_interactive() -> bool:
    return sys.stdin.isatty() and sys.stderr.isatty()


# --- prompts -------------------------------------------------------------------------------------

def say(text: str = "") -> None:
    print(text, file=sys.stderr)


def ask(prompt: str, default: str | None = None, *, reader=None) -> str:
    """One line from the user (prompt on stderr); Ctrl-D or Ctrl-C cancels."""
    suffix = f" [{default}]" if default else ""
    print(f"{prompt}{suffix}: ", end="", file=sys.stderr, flush=True)
    try:
        answer = (reader or input)("").strip()
    except (EOFError, KeyboardInterrupt):
        raise WriteConfigError("cancelled; nothing was written") from None
    return answer or (default or "")


def ask_yes_no(prompt: str, default: bool, *, reader=None) -> bool:
    answer = ask(f"{prompt} ({'Y/n' if default else 'y/N'})", reader=reader).lower()
    return default if not answer else answer.startswith("y")


def choose_model(models: list[dict], *, reader=None) -> str:
    say("Models:")
    for i, m in enumerate(models, 1):
        say(f"  {i:>2}. {m.get('name')}  ({m.get('qid') or 'no QID'})")
    answer = ask("Model (number, name or QID)", reader=reader)
    if answer.isdigit() and 1 <= int(answer) <= len(models):
        m = models[int(answer) - 1]
        return m.get("qid") or m["name"]
    return answer


def describe_model(model: dict) -> None:
    say(f"Model {model.get('name')} ({model.get('qid') or 'no QID'})")
    say(f"  image {model['docker_image']}:{model.get('docker_tag') or 'latest'}")
    if model.get("description"):
        say("  " + str(model["description"]).strip().splitlines()[0][:100])


def parameter_prompts(schema: object, skip: set[str] = frozenset(), *, reader=None) -> dict:
    """Ask for the model's own parameters from its JSON Schema; returns the config entered.

    Required parameters are asked until they have a value. An optional one is left out when
    the answer is empty and the card declares no default. Nothing is invented as a default.
    """
    props = schema.get("properties") if isinstance(schema, dict) else None
    if not isinstance(props, dict) or not props:
        return {}
    required = set(schema.get("required") or [])
    config: dict = {}
    for name, spec in props.items():
        if name in skip or not isinstance(spec, dict):
            continue
        facts = [spec.get("type", "any")]
        for key in ("minimum", "maximum"):
            if key in spec:
                facts.append(f"{key} {spec[key]}")
        if "enum" in spec:
            facts.append("one of " + ", ".join(map(json.dumps, spec["enum"])))
        if spec.get("unit"):
            facts.append(str(spec["unit"]))
        say(f"\n{name}{' (required)' if name in required else ''}: " + "; ".join(map(str, facts)))
        if spec.get("description"):
            say("  " + str(spec["description"]).strip())
        default = json.dumps(spec["default"]) if "default" in spec else None
        while True:
            answer = ask(f"  {name}", default, reader=reader)
            if not answer:
                if name in required:
                    say("  a value is required")
                    continue
                break
            try:
                config[name] = parse_value(answer, spec.get("type"))
            except ValueError as exc:
                say(f"  {exc}")
                continue
            break
    return config


def parse_value(text: str, type_: object):
    if type_ == "string":
        try:
            value = json.loads(text)
            return value if isinstance(value, str) else text
        except json.JSONDecodeError:
            return text
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        raise ValueError(f"'{text}' is not valid JSON (numbers, true/false, [..] and {{..}} are written as JSON)") from None
    kinds = {"integer": int, "number": (int, float), "boolean": bool, "array": list, "object": dict}
    expected = kinds.get(type_ if isinstance(type_, str) else "")
    if expected and (not isinstance(value, expected) or (type_ in ("integer", "number") and isinstance(value, bool))
                     or (type_ == "integer" and isinstance(value, float))):
        raise ValueError(f"expected {type_}")
    return value


def verified_version(doip, qid: str, component: str) -> str | None:
    """The newest commit of the object, if that commit really serves ``component``; else None."""
    try:
        commit = doip.latest_version(qid)
        if not commit:
            return None
        chunks = iter(doip.download(qid, component, version=commit))
        try:
            next(chunks, b"")
        finally:
            getattr(chunks, "close", lambda: None)()
        return commit
    except (httpx.HTTPError, ValueError):
        return None


def prompt_inputs(api, doip, doip_url: str | None, *, reader=None) -> tuple[list[list[str]], list[str] | None]:
    """Ask for the input files (and a query for each); returns (input_data_files, sql)."""
    files: list[list[str]] = []
    queries: list[str] = []
    while True:
        say(f"\nInput file {len(files) + 1}")
        answer = ask("  dataset number, dataset QID, or a DOIP / lakefs:// address", reader=reader)
        uri = answer
        if not answer.startswith(_SCHEMES):
            uri = pick_component(api, doip, doip_url, answer, reader=reader)
        try:
            check_uri(uri)
        except WriteConfigError as exc:
            say(f"  {exc}")
            continue
        name = ask("  file name the model expects", DEFAULT_INPUT_NAME, reader=reader)
        try:
            check_file_name(name, "  file name")
        except WriteConfigError as exc:
            say(f"  {exc}")
            continue
        if any(name == n for _, n in files):
            say("  the file name is already used by another input")
            continue
        query = ask("  optional DuckDB query on the table df (empty: none)", reader=reader)
        files.append([uri, name])
        queries.append(query)
        if not ask_yes_no("Add another input file?", False, reader=reader):
            return files, trim_sql(queries)


def pick_component(api, doip, doip_url: str | None, answer: str, *, reader=None) -> str:
    """From a dataset (number or QID) to the DOIP URL of one of its files, optionally pinned."""
    if not doip_url:
        raise WriteConfigError("choosing a dataset file needs the DOIP server: set EPISERVE_DOIP_URL or "
                               "--doip-url, or give the address of the file directly")
    datasets = api.list_datasets()
    if answer.isdigit() or not answer:
        for i, d in enumerate(datasets, 1):
            say(f"  {i:>3}. {d.get('name')}  ({d.get('qid')})")
        answer = ask("  dataset (number or QID)", reader=reader)
    qid = answer
    if answer.isdigit() and 1 <= int(answer) <= len(datasets):
        qid = datasets[int(answer) - 1]["qid"]
    qid = qid.upper()
    try:
        components = doip.list_components(qid)
    except httpx.HTTPError as exc:
        raise WriteConfigError(f"cannot list the files of {qid}: {exc}") from exc
    if not components:
        raise WriteConfigError(f"{qid} has no files")
    for i, c in enumerate(components, 1):
        say(f"  {i:>3}. {c['id']}  {c.get('mediaType', '')}")
    pick = ask("  file (number)", reader=reader)
    if not pick.isdigit() or not 1 <= int(pick) <= len(components):
        raise WriteConfigError("no file chosen")
    component = components[int(pick) - 1]["id"]
    if quote(component, safe="/") != component or "%" in component:
        raise WriteConfigError(
            f"the file '{component}' of {qid} has a name that needs URL encoding. The model runner uses the path "
            "of a DOIP address as written and does not decode it, so the address would point to another name. "
            "Choose another file or rename it")
    uri = f"{doip_url.rstrip('/')}/doip/retrieve/{qid}/{component}"
    if ask_yes_no("  pin the current version of the data (?version=)?", True, reader=reader):
        commit = verified_version(doip, qid, component)
        if commit:
            return f"{uri}?version={commit}"
        say("  no version could be verified for this file: the input stays unpinned")
    say("  unpinned: the model runner will try to pin the current version when the run starts")
    return uri
