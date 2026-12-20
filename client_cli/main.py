import argparse
import json
import os
import re
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


def _print_banner() -> None:
    if os.name == "nt":
        import ctypes
        ctypes.windll.kernel32.SetConsoleMode(
            ctypes.windll.kernel32.GetStdHandle(-11), 7
        )
    CYAN = "\033[36m"
    RESET = "\033[0m"
    banner = (
        "\n"
        "██████  ████▄   ██   ████  ██████  ████▄   ██   ██  ██████\n"
        "██▄▄    ██▄▄█▀  ██  ▄▄▄██  ██▄▄    ██▄▄█▀   ██ ██   ██▄▄  \n"
        "██████  ██      ██  ████▀  ██████  ██  ▀█    ▀█▀    ██████\n"
        "\n"
        "        Epidemiological Surveillance Platform\n"
    )
    print(CYAN + banner + RESET, file=sys.stderr)

import httpx

from client_cli import update_check
from episerve_client.api_client import pin_of
from client_cli import write_config
from episerve_client import EpiserveApiClient, EpisserveCkanClient, EpiserveDoipClient
from episerve_client.version import __version__


# --- helpers ---

def _out(data, raw: bool) -> None:
    print(json.dumps(data) if raw else json.dumps(data, indent=2, ensure_ascii=False))


def _verdict(result, dry: bool) -> None:
    """After the JSON of a check or write, say in words what it means (on stderr, so the JSON stays clean)."""
    if not isinstance(result, dict) or "valid" not in result:
        return
    issues = result.get("issues") or []
    if result["valid"] and not issues:
        print("\n  ✓ No errors found." + (" Nothing was written (dry run); run it again without --dry-run to apply."
                                          if dry else ""), file=sys.stderr)
        return
    errors = [i for i in issues if not isinstance(i, dict) or i.get("severity", "error") == "error"]
    print(f"\n  {'✗' if not result['valid'] else '!'} {len(errors) if not result['valid'] else len(issues)} "
          f"{'error(s)' if not result['valid'] else 'warning(s)'} found (see \"issues\" above)."
          + (" Nothing was written." if not result["valid"] or dry else ""), file=sys.stderr)


def _api(args) -> EpiserveApiClient:
    url = args.api_url or os.environ.get("EPISERVE_API_URL", "https://my-api-server")
    key = args.api_key or os.environ.get("EPISERVE_API_KEY") or None
    print(f"  → {url}", file=sys.stderr)
    return EpiserveApiClient(url, key)


def _ckan(args) -> EpisserveCkanClient:
    url = args.ckan_url or os.environ.get("EPISERVE_CKAN_URL", "https://my-ckan-server")
    print(f"  → {url}", file=sys.stderr)
    return EpisserveCkanClient(url)


def _doip(args) -> EpiserveDoipClient:
    url = args.doip_url or os.environ.get("EPISERVE_DOIP_URL", "https://my-doip-server")
    print(f"  → {url}", file=sys.stderr)
    return EpiserveDoipClient(url)


# --- update check ---

def _maybe_announce_update(args) -> None:
    """Print an update notice on stderr when a newer release exists.

    Best-effort and silent on every failure, so it never affects the command's
    output or exit code.
    """
    if not update_check.should_check(no_update_check=args.no_update_check):
        return
    info = update_check.check_for_update(__version__)
    if info:
        print(update_check.format_notice(info), file=sys.stderr)


def _run_cli_version() -> int:
    """Handle ``--cli-version``: print the version, then report on updates.

    The version goes to stdout so it can be captured; the update status goes to
    stderr. This queries the network directly (bypassing the cache) and reports
    failures rather than staying silent.

    Returns:
        int: 0 when up to date (or a development build), 1 when a newer release
        exists, 2 when the lookup itself failed.
    """
    print(f"episerve {__version__}")
    if update_check._is_placeholder(update_check.parse_version(__version__)):
        print("No update check was performed: this is a development build.", file=sys.stderr)
        return 0
    try:
        info = update_check.check_explicitly(__version__)
    except Exception:
        print(f"Cannot reach {update_check.HOST} to check for updates.", file=sys.stderr)
        return 2
    if info:
        print(update_check.format_notice(info), file=sys.stderr)
        return 1
    print("This is the latest release.", file=sys.stderr)
    return 0


# --- command handlers ---

def cmd_login(args):
    if getattr(args, "login_command", None) == "status":
        cmd_login_status(args)
        return

    username = args.username or os.environ.get("EPISERVE_USERNAME")
    password = args.password or os.environ.get("EPISERVE_PASSWORD")

    if not username or not password:
        print(
            "Authenticate and save the daily token to .env:\n"
            "  episerve login -u <email> -p <password>\n"
            "\n"
            "Or set EPISERVE_USERNAME and EPISERVE_PASSWORD in .env to skip the flags.\n"
            "\n"
            "Check whether the stored token is still valid:\n"
            "  episerve login status",
            file=sys.stderr,
        )
        sys.exit(0)

    url = args.api_url or os.environ.get("EPISERVE_API_URL", "https://my-api-server")
    result = EpiserveApiClient(url).get_token(username, password)
    token = result["token"]
    expires_at = result["expires_at"]

    env_path = Path(".env")
    if env_path.exists():
        lines = env_path.read_text().splitlines()
        new_lines, updated = [], False
        for line in lines:
            if line.startswith("EPISERVE_API_KEY="):
                new_lines.append(f"EPISERVE_API_KEY={token}")
                updated = True
            else:
                new_lines.append(line)
        if not updated:
            new_lines.append(f"EPISERVE_API_KEY={token}")
        env_path.write_text("\n".join(new_lines) + "\n")
    else:
        env_path.write_text(f"EPISERVE_API_KEY={token}\n")

    print(f"Token saved to .env (valid until {expires_at})", file=sys.stderr)


def cmd_login_status(args):
    result = _api(args).get_token_status()
    print(f"Token is valid. Expires at: {result['expires_at']} UTC", file=sys.stderr)


def cmd_health(args):
    _out(_api(args).health(), args.raw)


def cmd_list(args):
    if args.type is None:
        args._list_parser.print_help(sys.stderr)
        sys.exit(0)
    if args.status and args.type not in ("pathogen-cards", "scenario-cards"):
        args._list_parser.error("--status is only for 'list pathogen-cards' and 'list scenario-cards'")
    client = _api(args)
    if args.type == "pathogen-cards":
        result = client.list_pathogen_cards(args.status or "published")
    elif args.type == "scenario-cards":
        result = client.list_scenario_cards(args.status or "published")
    else:
        result = {
            "datasets":     client.list_datasets,
            "models":       client.list_models,
            "runs":         client.list_runs,
        }[args.type]()
    _out(result, args.raw)


def cmd_item_show(args):
    _out(_ckan(args).show(args.qid), args.raw)


def cmd_item_list_components(args):
    _out(_doip(args).list_components(args.qid), args.raw)


def cmd_item_download(args):
    client = _doip(args)
    if args.output:
        path = Path(args.output)
        with path.open("wb") as f:
            for chunk in client.download(args.qid, args.component_id):
                f.write(chunk)
        print(f"Saved to {path}", file=sys.stderr)
    else:
        for chunk in client.download(args.qid, args.component_id):
            sys.stdout.buffer.write(chunk)


def _benchmark_ref(value: str):
    """A benchmark named on the command line: its id as int, or its QID in upper case."""
    if re.fullmatch(r"[0-9]+", value):
        return int(value)
    if re.fullmatch(r"[Qq][0-9]+", value):
        return value.upper()
    raise argparse.ArgumentTypeError(f"{value!r} is neither a benchmark id (like 3) nor a QID (like Q1792274309877)")


def _load_json(raw: str):
    """Parse ``raw`` as the path of a JSON file or as inline JSON; exit with an error if it is neither."""
    try:
        with open(raw) as f:
            return json.load(f)
    except json.JSONDecodeError as exc:
        print(f"Error: the file '{raw}' is not valid JSON: {exc}", file=sys.stderr)
        sys.exit(1)
    except UnicodeDecodeError:
        print(f"Error: the file '{raw}' is not a text file in UTF-8.", file=sys.stderr)
        sys.exit(1)
    except (FileNotFoundError, IsADirectoryError, OSError):
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            print(f"Error: '{raw}' is neither a valid file path nor valid JSON.", file=sys.stderr)
            sys.exit(1)


def cmd_run_write_config(args):
    """Prepare the request for ``run start``: from options, or with prompts when values are missing."""
    wc = write_config
    try:
        _write_config(args, wc)
    except wc.WriteConfigError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
    except httpx.HTTPError as exc:
        print(f"Error: the platform could not be reached: {exc}", file=sys.stderr)
        sys.exit(1)


def _write_config(args, wc) -> None:
    if not args.output:
        raise wc.WriteConfigError("--output <file> is required ('-' writes to stdout)")
    if args.model_digest:
        wc.check_digest(args.model_digest)
    spec = None
    if args.from_spec:
        if args.input or args.sql:
            raise wc.WriteConfigError("--from-spec fixes the inputs and queries; do not combine it with --input or --sql")
        spec = wc.read_spec(_load_json(args.from_spec))
    user_config = _load_json(args.config) if args.config else None
    if user_config is not None and not isinstance(user_config, dict):
        raise wc.WriteConfigError("--config must be a JSON object")
    if args.output != "-" and Path(args.output).exists() and not args.force:
        raise wc.WriteConfigError(f"{args.output} exists; pass --force to overwrite it")

    if args.sql and not args.input:
        raise wc.WriteConfigError("--sql needs --input: each query belongs to the file of an --input")
    interactive = wc.is_interactive()
    missing = [opt for opt, absent in (("--model", not args.model), ("--input", not args.input and not spec),
                                       ("--config", user_config is None and not interactive and not spec)) if absent]
    if missing and not interactive:
        raise wc.WriteConfigError("missing " + ", ".join(missing) + " (no terminal, so nothing can be asked)")

    api = _api(args)
    models = api.list_models()
    ref = args.model or wc.choose_model(models)
    model = wc.resolve_model(models, ref)
    wc.describe_model(model)

    doip_url = args.doip_url or os.environ.get("EPISERVE_DOIP_URL")
    doip = EpiserveDoipClient(doip_url) if doip_url else None
    if spec:
        input_files, sql = spec["input_data_files"], wc.trim_sql(list(spec["data_transformation_sql"]))
    elif args.input:
        input_files = wc.parse_inputs(args.input)
        sql = wc.parse_sql_options(args.sql or [], input_files)
    else:
        input_files, sql = wc.prompt_inputs(api, doip, doip_url)

    spec_config = spec["config"] if spec else {}
    if user_config is None:
        user_config = (wc.parameter_prompts(model.get("parameters"), skip=set(spec_config))
                       if interactive else {})
    config = wc.merge_config(spec_config, user_config)

    notes = wc.check_hosts(input_files, wc.platform_doip_hosts(models, api.list_datasets()),
                          allow_unverified=args.allow_unverified_host)
    warnings, checked = wc.check_config(api, model, config)
    if args.model_digest:
        warnings.append("--model-digest pins the image, but the config was checked against the current model card")
    request = wc.build_request(model, input_files, sql, config, model_tag=args.model_tag, model_digest=args.model_digest)
    wc.say("\nRequest:")
    wc.say(json.dumps(request, indent=2))
    for text in warnings:
        wc.say(f"Warning: {text}")
    unpinned = [name for uri, name in input_files if "?version=" not in uri]
    if unpinned:
        wc.say("Not pinned in this file: " + ", ".join(unpinned) + ". The runner tries to pin the current version "
               "when the run starts; that can fail, so the file alone does not make the run reproducible.")
    for text in notes:
        wc.say(f"Note: {text}")
    if checked:
        wc.say("Checked: the config against the model card. Not checked: that the input files have the columns "
               "and format the model expects.")
    else:
        wc.say("Not checked: the config (the model card declares no parameters) and the input files.")
    if interactive and warnings and not wc.ask_yes_no("Save anyway?", False):
        raise wc.WriteConfigError("cancelled; nothing was written")
    wc.write_request(request, args.output, force=args.force)
    if args.output != "-":
        wc.say(f"Saved {args.output}. Start the run with: episerve run start {args.output}")
    else:
        wc.say("Redirect the output to a file, then start the run with: episerve run start <file>")


def cmd_run_start(args):
    params = _load_json(args.params)
    client = _api(args)
    try:
        result = (client.trigger_model_run(params, dry_run=True) if args.dry_run
                  else client.trigger_model_run(params))
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
    _out(result, args.raw)
    if args.dry_run:
        for warning in result.get("warnings", []):
            print(f"Warning: {warning}", file=sys.stderr)
        if result.get("config_checked") is not True:
            print("Model parameters were not checked; no run was started.", file=sys.stderr)
            sys.exit(1)
        print("Model parameters passed validation; no run was started.", file=sys.stderr)


def cmd_check_config(args):
    result = _api(args).check_model_config(args.model, _load_json(args.config))
    _out(result, args.raw)
    if result.get("valid") is False:
        sys.exit(1)


def cmd_validate(args):
    result = _api(args).validate(_load_json(args.document), args.spec, args.spec_version)
    _out(result, args.raw)
    if not result.get("valid"):
        sys.exit(1)


def cmd_run_show(args):
    _out(_api(args).get_run(args.run_id), args.raw)


def _release(args) -> dict:
    release = getattr(args, "release", None)
    return {"release": release} if release else {}


def _bump(args) -> dict:
    return {"bump": "major"} if args.major else {}


def _diff_value(value) -> str:
    return json.dumps(value, ensure_ascii=False)


def _diff_fields(fields: list[dict], indent: str) -> list[str]:
    lines = []
    for change in fields:
        lines.append(f"{indent}{change['field']}")
        if "old" in change:
            lines.append(f"{indent}  - {_diff_value(change['old'])}")
        if "new" in change:
            lines.append(f"{indent}  + {_diff_value(change['new'])}")
    return lines


def _diff_text(diff: dict) -> str:
    def side(s):
        label = s["release"] if s["status"] in ("published", "draft") else f"{s['release']} ({s['status']})"
        return f"{label} [{s['commit'][:8]}]"

    lines = [f"{diff['qid']}  {side(diff['from'])} -> {side(diff['to'])}"]
    if not diff["fields"] and not diff["records"]:
        return "\n".join([*lines, "", "No changes."])
    if diff["fields"]:
        lines += ["", "Card", *_diff_fields(diff["fields"], "  ")]
    for record in diff["records"]:
        lines += ["", f"{record['id']}  {record['change']}"]
        if "record" in record:
            r = record["record"]
            for key in ("parameter", "unit", "summary", "context", "source"):
                if r.get(key) is not None:
                    value = r[key] if isinstance(r[key], str) else _diff_value(r[key])
                    lines.append(f"  {key}: {value}")
        else:
            lines += _diff_fields(record["fields"], "  ")
    return "\n".join(lines)


def cmd_pathogen_card(args):
    if args.card_command is None:
        args._card_parser.print_help(sys.stderr)
        sys.exit(0)
    client = _api(args)
    command = args.card_command
    dry = getattr(args, "dry_run", False)
    if command == "pin":
        pin = None
        if not args.commit:
            card = client.get_pathogen_card(args.qid, release=args.release)
            pin = pin_of(card)
            if pin is None and args.release:
                sys.exit(f"Version {args.release} of {args.qid} is {card.get('status') or 'not published'}; it cannot be pinned.")
        if pin:
            print(f"  version {pin['version']}", file=sys.stderr)
        else:
            result = _doip(args).pin_pathogen_card(args.qid, args.commit)
            pin = result["pin"]
            print("  no published version is pinned: a scenario with this pin cannot be published", file=sys.stderr)
        _out(pin, args.raw)
        return
    if command == "diff":
        result = client.get_pathogen_card_diff(args.qid, args.from_release, args.to_release)
        if args.json or args.raw:
            _out(result, args.raw)
        else:
            print(_diff_text(result))
        return
    if command == "show":
        result = client.get_pathogen_card(args.qid, version=args.commit, **_release(args))
    elif command == "evidence":
        result = client.get_pathogen_evidence(
            args.qid, parameter=args.parameter, subtype=args.subtype,
            include_excluded=args.include_excluded, version=args.commit,
            age=args.age, sex=args.sex, population=args.population, category=args.category, **_release(args))
    elif command == "model-parameters":
        result = client.get_pathogen_model_parameters(args.qid, args.formalism, subtype=args.subtype,
                                                      version=args.commit, **_release(args))
    elif command == "export":
        card = client.get_pathogen_card_document(args.qid, version=args.commit)
        with open(args.output, "w", encoding="utf-8") as f:
            json.dump(card["card"], f, indent=1, ensure_ascii=False)
            f.write("\n")
        result = {"qid": card["qid"], "version": card["version"], "card_version": card.get("card_version", ""),
                  "status": card["status"], "file": args.output,
                  "next": f"edit the file, then: pathogen-card put {card['qid']} {args.output} --base {card['version']}"}
    elif command == "create":
        result = client.create_pathogen_card(args.name, args.display_name, args.license, _load_json(args.card),
                                             description=args.description or "", dry_run=dry)
    elif command == "update":
        result = client.update_pathogen_card(args.qid, _load_json(args.fields), base=args.base, dry_run=dry)
    elif command == "add-subtype":
        result = client.add_pathogen_card_subtype(args.qid, args.subtype_id, args.name, dry_run=dry)
    elif command == "rename-subtype":
        result = client.rename_pathogen_card_subtype(args.qid, args.subtype_id, args.name, dry_run=dry)
    elif command == "remove-subtype":
        result = client.remove_pathogen_card_subtype(args.qid, args.subtype_id, dry_run=dry)
    elif command == "add-record":
        kwargs = {"from_publication": args.from_publication} if args.from_publication else {}
        result = client.add_pathogen_card_records(args.qid, _load_json(args.records), dry_run=dry, **kwargs)
    elif command == "update-record":
        result = client.update_pathogen_card_record(args.qid, args.record_id, _load_json(args.patch),
                                                    base=args.base, dry_run=dry)
    elif command == "exclude":
        result = client.exclude_pathogen_card_record(args.qid, args.record_id, args.reason, dry_run=dry)
    elif command == "supersede":
        result = client.supersede_pathogen_card_record(args.qid, args.record_id, args.by, dry_run=dry)
    elif command == "include":
        result = client.include_pathogen_card_record(args.qid, args.record_id, dry_run=dry)
    elif command == "review":
        result = client.review_pathogen_card_records(args.qid, args.record_ids,
                                                     "unchecked" if args.unchecked else "checked",
                                                     base=args.base, dry_run=dry)
    elif command == "publish":
        result = client.publish_pathogen_card(args.qid, dry_run=dry, **_bump(args))
    elif command == "withdraw":
        result = client.withdraw_pathogen_card(args.qid, args.card_release, args.reason, dry_run=dry)
    elif command == "put":
        result = client.replace_pathogen_card(args.qid, _load_json(args.card), args.base, dry_run=dry)
    else:  # history
        result = client.get_pathogen_card_history(args.qid, args.record_id)
    if dry and not getattr(args, "show_card", False) and isinstance(result, dict):
        result = {k: v for k, v in result.items() if k not in ("card", "fdo")}
    _out(result, args.raw)
    _verdict(result, dry)


def cmd_scenario_card(args):
    if args.scenario_command is None:
        args._scenario_parser.print_help(sys.stderr)
        sys.exit(0)
    client = _api(args)
    command = args.scenario_command
    dry = getattr(args, "dry_run", False)
    if command == "show":
        result = client.get_scenario_card(args.qid, version=args.commit, **_release(args))
        _out(result, args.raw)
        if result.get("valid") is False:
            sys.exit(1)
        return
    if command == "model-parameters":
        _out(client.get_scenario_model_parameters(args.qid, args.formalism, version=args.commit, **_release(args)),
             args.raw)
        return
    if command == "export":
        stored = client.get_scenario_card_document(args.qid, version=args.commit)
        with open(args.output, "w", encoding="utf-8") as f:
            json.dump(stored["card"], f, indent=2, ensure_ascii=False)
            f.write("\n")
        result = {"qid": stored["qid"], "version": stored["version"], "card_version": stored.get("card_version", ""),
                  "status": stored["status"], "file": args.output,
                  "next": f"edit the file, then: scenario-card put {stored['qid']} {args.output} "
                          f"--base {stored['version']}"}
    elif command == "create":
        result = client.create_scenario_card(args.display_name, _load_json(args.card),
                                             description=args.description or "", license=args.license,
                                             dry_run=dry)
    elif command == "put":
        result = client.replace_scenario_card(args.qid, _load_json(args.card), args.base, dry_run=dry)
    elif command == "update":
        result = client.update_scenario_card(args.qid, _load_json(args.fields), base=args.base, dry_run=dry)
    elif command == "pdf":
        with open(args.file, "rb") as f:
            data = f.read()
        result = client.put_scenario_card_pdf(args.qid, data, title=args.title, base=args.base, dry_run=dry)
    elif command == "pdf-remove":
        result = client.delete_scenario_card_pdf(args.qid, base=args.base, dry_run=dry)
    elif command == "pdf-get":
        data = client.get_scenario_card_pdf(args.qid, version=args.commit)
        with open(args.output, "wb") as f:
            f.write(data)
        result = {"qid": args.qid, "file": args.output, "bytes": len(data)}
    elif command == "publish":
        result = client.publish_scenario_card(args.qid, dry_run=dry, **_bump(args))
    elif command == "withdraw":
        result = client.withdraw_scenario_card(args.qid, args.card_release, args.reason, dry_run=dry)
    else:  # history
        result = client.get_scenario_card_history(args.qid)
    if dry and not getattr(args, "show_card", False) and isinstance(result, dict):
        result = {k: v for k, v in result.items() if k not in ("card", "fdo")}
    _out(result, args.raw)
    _verdict(result, dry)


def cmd_publication(args):
    if args.publication_command is None:
        args._publication_parser.print_help(sys.stderr)
        sys.exit(0)
    client = _api(args)
    command = args.publication_command
    dry = getattr(args, "dry_run", False)
    if command == "list":
        result = client.list_publications(keyword=args.keyword, year=args.year, q=args.text)
    elif command == "keywords":
        result = client.list_publication_keywords()
    elif command == "show":
        result = client.get_publication(args.qid, version=args.commit)
        _out(result, args.raw)
        if result.get("issues") and any(i.get("severity") == "error" for i in result["issues"]):
            sys.exit(1)
        return
    elif command == "export":
        stored = client.get_publication_document(args.qid, version=args.commit)
        with open(args.output, "w", encoding="utf-8") as f:
            json.dump(stored["record"], f, indent=2, ensure_ascii=False)
            f.write("\n")
        result = {"qid": stored["qid"], "version": stored["version"], "record_version": stored.get("record_version", ""),
                  "file": args.output,
                  "next": f"edit the file, then: publication put {stored['qid']} {args.output} --base {stored['version']}"}
    elif command == "add":
        record = _load_json(args.file)
        publication = record.get("publication", record) if isinstance(record, dict) else record
        keywords = (args.keyword if args.keyword is not None
                    else record.get("keywords", []) if isinstance(record, dict) else [])
        result = client.create_publication(publication, keywords, license=args.license, dry_run=dry)
    elif command == "import-doi":
        result = client.import_publication(args.doi, args.keyword or [], license=args.license, dry_run=dry)
    elif command == "set-keywords":
        result = client.set_publication_keywords(args.qid, args.keywords, base=args.base, dry_run=dry)
    elif command == "put":
        result = client.replace_publication(args.qid, _load_json(args.file), args.base, dry_run=dry)
    elif command == "set":
        fields = {}
        if args.abstract is not None:
            fields["abstract"] = args.abstract
        if args.abstract_file:
            with open(args.abstract_file, encoding="utf-8") as f:
                fields["abstract"] = f.read().strip()
        if args.remove_abstract:
            fields["abstract"] = None
        if not fields:
            print("error: give --abstract, --abstract-file or --remove-abstract", file=sys.stderr)
            sys.exit(2)
        result = client.set_publication_fields(args.qid, dry_run=dry, **fields)
    elif command == "delete":
        result = client.delete_publication(args.qid, force=args.force, dry_run=dry)
    else:  # history
        result = client.get_publication_history(args.qid)
    if dry and not getattr(args, "show_record", False) and isinstance(result, dict):
        result = {k: v for k, v in result.items() if k not in ("record", "fdo")}
    _out(result, args.raw)
    _verdict(result, dry)


def cmd_benchmark(args):
    if args.benchmark_command is None:
        args._benchmark_parser.print_help(sys.stderr)
        sys.exit(0)
    client = _api(args)
    command = args.benchmark_command
    if command == "list":
        result = client.list_benchmarks()
    elif command == "drafts":
        result = client.list_benchmark_drafts()
    elif command == "show":
        result = client.get_benchmark(args.id)
    elif command == "create":
        result = client.create_benchmark(**_load_json(args.params))
    elif command == "update":
        result = client.update_benchmark(args.id, **_load_json(args.params))
    elif command == "check":
        result = client.check_benchmark(args.id)
    elif command == "finalize":
        result = client.finalize_benchmark(args.id)
    elif command == "copy":
        result = client.copy_benchmark(args.id)
    elif command == "publish":
        result = client.publish_benchmark(args.id)
    elif command == "delete":
        client.delete_benchmark(args.id)
        print(f"Benchmark {args.id} deleted.", file=sys.stderr)
        return
    elif command == "retire":
        client.retire_benchmark(args.id)
        print(f"Benchmark {args.id} retired.", file=sys.stderr)
        return
    elif command == "run-spec":
        result = client.get_benchmark_run_spec(args.id)
    elif command == "leaderboard":
        result = client.get_leaderboard(args.id, args.rank_by, args.all_runs)
    elif command == "add-entry":
        result = client.add_benchmark_entry(args.id, args.run_qid)
    else:  # remove-entry
        client.remove_benchmark_entry(args.id, args.entry_id)
        print(f"Entry {args.entry_id} removed from benchmark {args.id}.", file=sys.stderr)
        return
    _out(result, args.raw)


# --- parser ---

def _print_short_help(parser: argparse.ArgumentParser) -> None:
    print(parser.description + "\n", file=sys.stderr)
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            print("positional arguments:", file=sys.stderr)
            print(f"  {action.metavar}", file=sys.stderr)
            for choice in action._choices_actions:
                print(f"    {choice.dest:<20} {choice.help}", file=sys.stderr)
            break
    print("\noptions:", file=sys.stderr)
    print("  -h, --help           show extended help and exit", file=sys.stderr)


_ENV_HELP = """\
environment (read from the shell or from ./.env; flags win over both):
  EPISERVE_API_URL                  API server        (--api-url)
  EPISERVE_CKAN_URL                 CKAN catalog      (--ckan-url)
  EPISERVE_DOIP_URL                 DOIP server       (--doip-url)
  EPISERVE_API_KEY                  daily token       (--api-key; 'login' saves it)
  EPISERVE_USERNAME / _PASSWORD     used by 'login' when -u/-p are not given
  EPISERVE_NO_CLIENT_UPDATE_CHECK=1 skip the automatic update check
"""

_LOGIN_NOTE = "requires a token: run 'episerve login' first (the token is valid for one day)."


def _add_global_options(target: argparse.ArgumentParser, *, top: bool) -> None:
    """Add the options shared by every command.

    On subcommands the defaults are suppressed so a value given before the command is not overwritten,
    which makes the options work both before and after the command name.
    """
    group = target.add_argument_group(
        "global options" if top else "global options (also accepted before the command)"
    )
    extra = {} if top else {"default": argparse.SUPPRESS}
    group.add_argument("--api-url", metavar="URL", help="API server URL (default: $EPISERVE_API_URL)", **extra)
    group.add_argument("--ckan-url", metavar="URL",
                       help="CKAN URL, used by 'item show' (default: $EPISERVE_CKAN_URL)", **extra)
    group.add_argument("--doip-url", metavar="URL",
                       help="DOIP server URL, used by 'item list-components' and 'item download' "
                            "(default: $EPISERVE_DOIP_URL)", **extra)
    group.add_argument("--api-key", metavar="KEY",
                       help="bearer token for commands that need a login (default: $EPISERVE_API_KEY)", **extra)
    group.add_argument("--raw", action="store_true", help="compact JSON output, no indentation", **extra)
    group.add_argument("--no-update-check", action="store_true",
                       help=f"skip the automatic update check (also {update_check.ENV_OPT_OUT}=1)", **extra)


def _command(subparsers, name: str, help_: str, *, usage: str, description: str,
             examples: str = "", notes: str = "") -> argparse.ArgumentParser:
    """Add a subcommand with a usage line, description, notes, examples and the global options."""
    epilog = ""
    if notes:
        epilog += notes.rstrip() + "\n\n"
    if examples:
        epilog += "examples:\n" + "".join(f"  {line}\n" for line in examples.strip().splitlines())
    parser = subparsers.add_parser(
        name, help=help_, usage=f"episerve [global options] {usage}", description=description,
        epilog=epilog or None, formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    _add_global_options(parser, top=False)
    return parser


def _subcommands(parser: argparse.ArgumentParser, dest: str):
    return parser.add_subparsers(dest=dest, required=False, metavar="<subcommand>", title="subcommands")


_BENCHMARK_FIELDS = """\
JSON fields:
  required   name, dataset_qid, target_column, date_column, test_start, test_end   (dates: YYYY-MM-DD)
  optional   description, filters, covariates, history_start, history_end, input_filename
  - filters: equality filters that together select a single series, e.g.
             [{"column": "Bundesland_id", "value": "5"}, {"column": "Altersgruppe", "value": "35-59"}]
             (filter_column/filter_value still work for one filter)
  - covariates: further data sources whose columns are added to the model input, e.g.
             [{"name": "wetter", "dataset_qid": "Q...", "date_column": "datum", "columns": ["temp"],
               "filters": [], "aggregation": "mean"}]   (aggregation: mean | sum | last)
  - history_end: empty = the last observation before test_start
  - input_filename: name the model sees (default input.parquet)
"""


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="episerve",
        usage="episerve [global options] <command> [<args>]",
        description="CLI for the EPISERVE epidemiological surveillance platform.\n"
                    "Run 'episerve <command> -h' for the details of a command.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        add_help=False,
        epilog="""examples:
  episerve login
  episerve health
  episerve list runs
  episerve run show Q1748526042817
  episerve benchmark leaderboard Q1792274309877 --rank-by mae
  episerve item download Q1748526042817 output/predictions.tsv -o predictions.tsv
  episerve --cli-version

""" + _ENV_HELP,
    )
    parser.add_argument("-h", "--help", action="help", default=argparse.SUPPRESS,
                        help="show this help and exit")
    parser.add_argument("--cli-version", "--version", dest="cli_version", action="store_true",
                        help="print this client's version, check whether a newer release exists and exit "
                             "(exit codes: 0 up to date, 1 update available, 2 check failed)")
    _add_global_options(parser, top=True)

    sub = parser.add_subparsers(dest="command", required=False, metavar="<command>", title="commands")

    # login
    login_p = _command(
        sub, "login", "Authenticate and manage tokens", usage="login [-u USER] [-p PASSWORD] | login status",
        description="Log in to the API server and save the daily token as EPISERVE_API_KEY in ./.env.\n"
                    "Commands that change data (run start, benchmark create/finalize/...) need it.",
        examples="episerve login -u alice -p secret\nepiserve login status",
        notes="Without -u/-p the values EPISERVE_USERNAME and EPISERVE_PASSWORD are used.",
    )
    login_p.add_argument("--username", "-u", metavar="<email>", help="email address of your account")
    login_p.add_argument("--password", "-p", metavar="<password>", help="password")
    login_sub = _subcommands(login_p, "login_command")
    _command(login_sub, "status", "Check whether the current token is valid and show expiry",
             usage="login status", description="Check the token in EPISERVE_API_KEY and show when it expires.")

    # health
    _command(sub, "health", "Check API server health", usage="health",
             description="Ask the API server whether it is up. Prints {\"status\": \"ok\"}.")

    # list
    list_p = _command(
        sub, "list", "List datasets, models, model runs, pathogen or scenario cards", usage="list <type> [--status STATUS]",
        description="List items from the EPISERVE API server as JSON.\n\n"
                    "types:\n"
                    "  datasets   processed datasets in the catalog (QID, name, description, DOIP link, ...)\n"
                    "  models     registered forecast models (docker image and tag, description, ...)\n"
                    "  runs       all model runs with status, timestamps and input/output files\n"
                    "  pathogen-cards\n"
                    "             what is known about a pathogen; by default only cards with a published version\n"
                    "  scenario-cards\n"
                    "             the start of a simulation (pathogen values, population, initial state);\n"
                    "             by default only published cards",
        notes="see also:\n"
              "  benchmark list     final benchmarks (episerve benchmark -h)\n"
              "  run show <QID>     one model run\n"
              "  item show <QID>    the full catalog record of any item",
        examples="episerve list runs\n"
                 "episerve --raw list datasets | jq '.[].qid'\n"
                 "episerve list pathogen-cards --status all\n"
                 "episerve list models --api-url http://localhost:8000",
    )
    list_p.add_argument("type", choices=["datasets", "models", "runs", "pathogen-cards", "scenario-cards"],
                        metavar="<type>", nargs="?", default=None,
                        help="datasets | models | runs | pathogen-cards | scenario-cards")
    list_p.add_argument("--status", choices=["published", "draft", "all"],
                        help="pathogen-cards and scenario-cards only (default: published)")
    list_p.set_defaults(_list_parser=list_p)

    # item
    item_p = _command(
        sub, "item", "Show an item or download its files by QID", usage="item <subcommand> <QID> ...",
        description="Look at any catalog item (dataset, model or model run) by its QID, e.g. Q1748526042817.\n"
                    "'show' reads the CKAN record; 'list-components' and 'download' use the DOIP server.",
        examples="episerve item show Q1748526042817\n"
                 "episerve item list-components Q1748526042817\n"
                 "episerve item download Q1748526042817 output/predictions.tsv -o predictions.tsv",
    )
    item_sub = _subcommands(item_p, "item_command")
    item_p.set_defaults(_item_parser=item_p)

    show_p = _command(item_sub, "show", "Show item details from CKAN", usage="item show <QID>",
                      description="Print the CKAN record of an item as JSON (needs --ckan-url).")
    show_p.add_argument("qid", metavar="<QID>", help="item id, e.g. Q1748526042817")

    lc_p = _command(item_sub, "list-components", "List FDO components via DOIP",
                    usage="item list-components <QID>",
                    description="List the files (components) of an item. Use the printed ids with 'item download'.")
    lc_p.add_argument("qid", metavar="<QID>", help="item id")

    dl_p = _command(
        item_sub, "download", "Download a component via DOIP", usage="item download <QID> <component-id> [-o FILE]",
        description="Download one file of an item from the DOIP server. Without -o the bytes go to stdout.",
        examples="episerve item download Q1748526042817 output/predictions.tsv -o predictions.tsv\n"
                 "episerve item download Q1748526042817 output/predictions.tsv | head",
    )
    dl_p.add_argument("qid", metavar="<QID>", help="item id")
    dl_p.add_argument("component_id", metavar="<component-id>",
                      help="component id as printed by 'item list-components', e.g. output/predictions.tsv")
    dl_p.add_argument("--output", "-o", metavar="<file>", help="output file path (default: stdout)")

    # check-config
    cc_p = _command(
        sub, "check-config", "Check a run config against a model's card, without starting a run",
        usage="check-config <model> <config>",
        description="Check a model's config (the 'config' of run start) against the parameters its\n"
                    "model card declares: types, ranges, required and unknown keys. Nothing is started.\n"
                    "Prints valid, the problems (the ones run start would be refused with) and the\n"
                    "config with the defaults filled in. Exit code 1 when the config is invalid.",
        notes="'list models' shows each model's parameters. valid is null when the card declares none.",
        examples="episerve check-config model__prediction__generic__timesfm "
                 "'{\"history_length\": 52, \"prediction_length\": 4}'\n"
                 "episerve check-config Q7611536028271 config.json",
    )
    cc_p.add_argument("model", metavar="<model>", help="model name or QID, as printed by 'list models'")
    cc_p.add_argument("config", metavar="<config>", help="path to a JSON file, or an inline JSON object")

    # validate
    val_p = _command(
        sub, "validate", "Validate a document (e.g. a model card) against a platform spec",
        usage="validate <document> [--spec SPEC] [--spec-version N]",
        description="Validate a JSON document against a spec of episerve_specs on the API server, e.g. a\n"
                    "model card (model-card.json in a model's repository) or an object's metadata record (<QID>.fdo.json).\n"
                    "Prints valid and the issues (errors and warnings, each with the path in the document).\n"
                    "Exit code 1 when there are errors.",
        notes="The spec is --spec if given, else the one the document's conformsTo names, else 'fdo' for a\n"
              "metadata record (@type DigitalObject), else 'benchmark-definition' for an older definition\n"
              "(kind episerve.benchmark-definition), else 'model-card'.\n"
              "The version is --spec-version if given, else the one the document's conformsTo names, else the newest.\n"
              "The same check runs offline with 'episerve-validate' from the episerve_specs package.",
        examples="episerve validate model-card.json\n"
                 "episerve validate Q6815749968914.fdo.json\n"
                 "episerve validate model-card.json --spec model-card --spec-version 1",
    )
    val_p.add_argument("document", metavar="<document>", help="path to a JSON file, or an inline JSON string")
    val_p.add_argument("--spec", metavar="<spec>", help="spec name (default: from conformsTo, else fdo, benchmark-definition or model-card)")
    val_p.add_argument("--spec-version", metavar="<N>", help="spec version (default: from conformsTo, else newest)")

    # run
    run_p = _command(sub, "run", "Prepare, start or show a model run", usage="run <subcommand> ...",
                     description="Prepare and start a model run, or show one, through the API server.")
    run_sub = _subcommands(run_p, "run_command")
    run_p.set_defaults(_run_parser=run_p)
    run_start_p = _command(
        run_sub, "start", "Start a model run via the API", usage="run start <params> [--dry-run]",
        description="Start a real model run: it consumes cluster resources. <params> is the path of a JSON\n"
                    "file or an inline JSON string. Returns at once with a run_id. That is the id of the\n"
                    "submitted workflow, not the QID of the run in the catalog; the QID exists once the\n"
                    "run is registered, and 'run show' takes the QID. --dry-run checks request fields and\n"
                    "the run permission and model configuration without submitting; it does not check inputs or execute\n"
                    "the model. Invalid or unchecked requests exit non-zero.",
        notes="JSON fields:\n"
              "  model_image             docker image, e.g. ghcr.io/the-episerve-consortium/model__prediction__...\n"
              "  model_tag               image tag (default latest)\n"
              "  input_data_files        list of [source_uri, target_filename] pairs (lakefs:// or DOIP URL)\n"
              "  config                  the model's own parameters, e.g. {\"horizon_weeks\": 4}\n"
              "  data_transformation_sql optional list, one DuckDB filter per input, run on a table 'df'\n\n"
              + _LOGIN_NOTE + " The user also needs the right 'runs'.",
        examples="episerve run start params.json\n"
                 "episerve run start '{\"model_image\": \"ghcr.io/...\", "
                 "\"input_data_files\": [[\"https://...\", \"input.parquet\"]], \"config\": {}}'\n"
                 "episerve benchmark run-spec Q1792274309877   # a ready-made start for a benchmark run",
    )
    run_start_p.add_argument("params", metavar="<params>", help="path to a JSON file, or an inline JSON string")
    run_start_p.add_argument("--dry-run", action="store_true", help="check request and model parameters without starting a run")
    run_wc_p = _command(
        run_sub, "write-config", "Prepare the request for 'run start' (nothing is started)",
        usage="run write-config --output <file> [--model M] [--input NAME=URI ...] [--config JSON]",
        description="Write the JSON request that 'run start' submits: the model's image, the input files, an\n"
                    "optional DuckDB query per input and the model's own parameters. Nothing is started and\n"
                    "nothing on the platform changes; no login is needed (a restricted input may need a token).\n"
                    "Missing values are asked for in a terminal; without one the command names the missing option.\n"
                    "The config is checked against the model card. The input files are not: their columns and\n"
                    "format stay your responsibility.",
        notes="Input addresses: a DOIP retrieve URL (https://.../doip/retrieve/<QID>/<file>[?version=<commit>]) or\n"
              "a lakefs:// URI. --from-spec keeps the inputs, queries and config of a 'benchmark run-spec' document;\n"
              "--input, --sql and a conflicting --config are then refused. --force overwrites the output file.",
        examples="episerve run write-config -o params.json\n"
                 "episerve run write-config --model Q7611536028271 \\\n"
                 "    --input 'input.parquet=https://doip.episerve.zib.de/doip/retrieve/Q1234567890123/data.parquet' \\\n"
                 "    --config '{\"history_length\": 52, \"prediction_length\": 4}' -o params.json\n"
                 "episerve benchmark run-spec Q1792274309877 > spec.json\n"
                 "episerve run write-config --from-spec spec.json --model Q7611536028271 -o params.json\n"
                 "episerve run start params.json",
    )
    run_wc_p.add_argument("--model", metavar="<QID|name>", help="the registered model (default: ask)")
    run_wc_p.add_argument("--input", metavar="<name>=<URI>", action="append", help="an input file (repeatable)")
    run_wc_p.add_argument("--sql", metavar="<name>=<query>", action="append",
                          help="DuckDB query for the input of that name (repeatable)")
    run_wc_p.add_argument("--config", metavar="<JSON|file>", help="the model's own parameters")
    run_wc_p.add_argument("--from-spec", metavar="<file>", help="a 'benchmark run-spec' document to start from")
    run_wc_p.add_argument("--model-tag", metavar="<tag>", help="image tag (default: the catalog's)")
    run_wc_p.add_argument("--model-digest", metavar="<sha256:...>", help="pin the image to this digest")
    run_wc_p.add_argument("--output", "-o", metavar="<file>", help="the file to write, or - for stdout")
    run_wc_p.add_argument("--allow-unverified-host", action="store_true",
                          help="accept DOIP addresses even if the platform lists no DOIP host to check them against")
    run_wc_p.add_argument("--force", action="store_true", help="overwrite an existing output file")
    run_show_p = _command(
        run_sub, "show", "Show the status of one model run via the API", usage="run show <run-QID>",
        description="Print status, timestamps, computation time and input/output files of one run as JSON.",
        examples="episerve run show Q1748526042817",
    )
    run_show_p.add_argument("run_id", metavar="<run-QID>", help="the run's QID, as printed by 'list runs'")

    # pathogen-card
    card_p = _command(
        sub, "pathogen-card", "Read, create and change pathogen cards", usage="pathogen-card <subcommand> <QID>",
        description="A pathogen card collects estimates of epidemiological parameters of one pathogen, each with\n"
                    "its source. It is published in versions (1.0, 1.1, 2.0); a card with status 'draft' is not a published version.\n\n"
                    "reading (no login):  show, evidence, diff, model-parameters, export, pin\n"
                    "changing (login, right 'pathogen-cards'):\n"
                    "  create, update, add-subtype, rename-subtype, remove-subtype,\n"
                    "  add-record, update-record, exclude, supersede, include, review, publish, withdraw, put,\n"
                    "  history\n\n"
                    "The server applies the rules of every change: new and changed records become unchecked, a\n"
                    "card with an unchecked record becomes a draft, card_version goes up, the card is validated\n"
                    "(an invalid result is refused and nothing is written) and committed; the catalog follows\n"
                    "within a minute. Every change takes --dry-run to see the result without writing it.",
        examples="episerve list pathogen-cards --status all\n"
                 "episerve pathogen-card show Q0591625990785\n"
                 "episerve pathogen-card evidence Q0591625990785 --parameter serial_interval\n"
                 "episerve pathogen-card add-record Q8256210769484 record.json --dry-run\n"
                 "episerve pathogen-card review Q8256210769484 ev-0136 ev-0137\n"
                 "episerve pathogen-card publish Q8256210769484",
    )
    card_sub = _subcommands(card_p, "card_command")
    card_p.set_defaults(_card_parser=card_p)

    def card_command(name, help_, *, description, usage, examples="", notes="", qid=True, commit=False,
                     write=False):
        p = _command(card_sub, name, help_, usage=f"pathogen-card {name} {usage}", description=description,
                     examples=examples, notes=notes)
        if qid:
            p.add_argument("qid", metavar="<QID>", help="card id, as printed by 'list pathogen-cards'")
        if commit:
            p.add_argument("--commit", metavar="<commit>", help="read the card at this lakeFS commit")
            p.add_argument("--release", metavar="<version>",
                           help="read this published version, e.g. 1.1, or 'working' for the card as it is now "
                                "(default: the latest published version)")
        if write:
            p.add_argument("--dry-run", action="store_true",
                           help="apply and validate the change, but write nothing")
            p.add_argument("--show-card", action="store_true",
                           help="with --dry-run: also print the card and its metadata record as they would be")
        return p

    def with_base(p, required=False):
        p.add_argument("--base", metavar="<commit>", required=required,
                       help="the version you read (from show/export): refuse the change if the card"
                            + (" " if required else " (or this record) ") + "changed since then")

    card_command("show", "Show a card with its validation result", usage="<QID> [--commit COMMIT]", commit=True,
                 description="Print a card: catalog fields, the card document and the validation issues.")
    ev_p = card_command(
        "evidence", "List the estimates of a card", commit=True,
        usage="<QID> [--category CATEGORY] [--parameter NAME] [--subtype ID] [--age YEARS] [--sex SEX]\n"
              "       [--population GROUP] [--include-excluded] [--commit COMMIT]",
        description="Print the records of a card. Excluded and superseded records are left out unless\n"
                    "--include-excluded is given. Check 'status' in the output: a draft is not a published version.\n"
                    "The parameters fall into four categories: transmission, infection_course (incubation,\n"
                    "latent and infectious period), clinical_course (hospital and ICU delays and stays) and\n"
                    "severity (risks); the output lists them under 'categories'.",
        examples="episerve pathogen-card evidence Q0591625990785 --subtype h1n1pdm09\n"
                 "episerve pathogen-card evidence Q0591625990785 --subtype none     # records without one\n"
                 "episerve pathogen-card evidence Q8256210769484 --parameter hospitalisation_risk --age 85\n"
                 "episerve pathogen-card evidence Q8256210769484 --category transmission",
    )
    ev_p.add_argument("--category", choices=["transmission", "infection_course", "clinical_course", "severity"],
                      help="records of the parameters of this category")
    ev_p.add_argument("--parameter", metavar="<name>", help="e.g. incubation_period, serial_interval")
    ev_p.add_argument("--subtype", metavar="<id>", help="a subtype id of the card, or 'none'")
    ev_p.add_argument("--age", metavar="<years>", type=float,
                      help="records whose age group contains this age (records without an age group are left out)")
    ev_p.add_argument("--sex", choices=["female", "male"], help="records of this sex")
    ev_p.add_argument("--population", metavar="<group>",
                      choices=["icu", "no_icu", "ventilated", "not_ventilated", "died", "survived"],
                      help="records of this clinical group: icu, no_icu, ventilated, not_ventilated, died, survived")
    ev_p.add_argument("--include-excluded", action="store_true", help="also list excluded and superseded records")

    mp_p = card_command(
        "model-parameters", "Show what a card gives a compartmental model (SIR, SEIR)", commit=True,
        usage="<QID> [FORMALISM] [--subtype ID] [--commit COMMIT]",
        description="Without FORMALISM: each formalism (sir, seir), the card parameters it needs and, per\n"
                    "subtype, which are ready, missing, ambiguous or invalid. With it: per subtype and input,\n"
                    "the records that could fill it, a status, a suggestion when exactly one record can be\n"
                    "used, warnings, and the rates derived from the suggestions (beta, sigma, gamma). Only\n"
                    "means, only a basic reproduction number as R0, only records of the subtype; nothing is\n"
                    "averaged. Computed from the card on every call.",
        examples="episerve pathogen-card model-parameters Q8256210769484\n"
                 "episerve pathogen-card model-parameters Q8256210769484 seir --subtype delta",
    )
    mp_p.add_argument("formalism", nargs="?", metavar="<formalism>", help="sir or seir (default: the overview)")
    mp_p.add_argument("--subtype", metavar="<id>", help="with a formalism: one subtype id of the card, or 'none'")

    exp_p = card_command(
        "export", "Save a card to a file for editing", usage="<QID> -o FILE [--commit COMMIT]",
        description="Write the card document, as stored now (the catalog may lag behind by a minute), to a\n"
                    "file and print the version it was read at. Edit the file, then upload it with\n"
                    "'put ... --base <version>'.",
        examples="episerve pathogen-card export Q8256210769484 -o card.json")
    exp_p.add_argument("--commit", metavar="<commit>", help="read the card at this lakeFS commit (default: the newest)")
    exp_p.add_argument("-o", "--output", required=True, metavar="<file>", help="where to write the card")

    cr_p = card_command(
        "create", "Create a card as a draft", qid=False, write=True,
        usage="<card> --name NAME --display-name TITLE --license ID [--description TEXT]",
        description="Create a pathogen card. <card> is a JSON file or inline JSON with pathogen, diseases,\n"
                    "subtypes, records and notes (spec pathogen-card; status, card_version and record ids are\n"
                    "set by the server). The QID is derived from --name; the metadata record is generated.",
        notes="Every record starts unchecked; the card is a draft until its records are reviewed and it is published.",
        examples="episerve pathogen-card create card.json --name pathogen-card-measles \\\n"
                 "    --display-name 'Pathogen card: Measles' --license cc-by --dry-run")
    cr_p.add_argument("card", metavar="<card>", help="path to a JSON file, or inline JSON")
    cr_p.add_argument("--name", required=True, metavar="<name>",
                      help="pathogen-card-<pathogen>, lower case with hyphens; gives the QID and never changes")
    cr_p.add_argument("--display-name", required=True, metavar="<title>", help="the title in the catalog")
    cr_p.add_argument("--license", required=True, metavar="<id>", help="a catalog licence id, e.g. cc-by, cc-zero")
    cr_p.add_argument("--description", metavar="<text>", help="the introduction shown in the catalog")

    up_p = card_command(
        "update", "Change the card's pathogen, diseases, notes, title, description or licence", write=True,
        usage="<QID> <fields> [--base COMMIT]",
        description="<fields> is a JSON object with any of: pathogen, diseases, notes (of the card) and\n"
                    "display_name, description, license (of the catalog entry). null removes a field.",
        examples="episerve pathogen-card update Q8256210769484 '{\"notes\": \"...\"}'")
    up_p.add_argument("fields", metavar="<fields>", help="path to a JSON file, or inline JSON")
    with_base(up_p)

    for name, help_, needs_name in (("add-subtype", "Declare a subtype", True),
                                    ("rename-subtype", "Change the name of a subtype (its id stays)", True),
                                    ("remove-subtype", "Remove a subtype no record uses", False)):
        p = card_command(name, help_, write=True, usage="<QID> <id>" + (" <name>" if needs_name else ""),
                         description=help_ + ".",
                         examples=f"episerve pathogen-card {name} Q8256210769484 omicron"
                                  + (" 'Omicron (B.1.1.529)'" if needs_name else ""))
        p.add_argument("subtype_id", metavar="<id>", help="the subtype id records use, e.g. h3n2")
        if needs_name:
            p.add_argument("name", metavar="<name>", help="display name")

    add_p = card_command(
        "add-record", "Add records", write=True, usage="<QID> <records>",
        description="Add one record (a JSON object) or several (a list). The server gives them the next free\n"
                    "ids and sets them to unchecked; ids and review in the input are ignored.\n"
                    "With --from-publication the source of every record (doi, year, title) is taken from a\n"
                    "publication in the catalog, so it is not typed by hand and the card links to the paper.",
        notes="The subtype of a record must be declared first (add-subtype). A publication must be in the\n"
              "catalog before --from-publication can name it: episerve publication import-doi <DOI>.",
        examples="episerve pathogen-card add-record Q8256210769484 record.json --dry-run\n"
                 "episerve pathogen-card add-record Q8256210769484 record.json --from-publication 10.1503/cmaj.091807")
    add_p.add_argument("records", metavar="<records>", help="path to a JSON file, or inline JSON")
    add_p.add_argument("--from-publication", metavar="<QID|DOI>", default=None,
                       help="take the source of every record from this publication of the catalog")

    ur_p = card_command(
        "update-record", "Change fields of one record", write=True, usage="<QID> <id> <patch> [--base COMMIT]",
        description="<patch> is a JSON merge patch: the fields given replace the record's, objects are merged,\n"
                    "null removes a field. The record becomes unchecked if its content changed.",
        examples="episerve pathogen-card update-record Q8256210769484 ev-0042 '{\"notes\": \"Table 2.\"}'")
    ur_p.add_argument("record_id", metavar="<id>", help="the record id, e.g. ev-0042")
    ur_p.add_argument("patch", metavar="<patch>", help="path to a JSON file, or inline JSON")
    with_base(ur_p)

    ex_p = card_command("exclude", "Mark a record as not to be used", write=True, usage="<QID> <id> --reason TEXT",
                        description="Set the record's excluded_reason. Records are never deleted.",
                        examples="episerve pathogen-card exclude Q8256210769484 ev-0042 --reason 'duplicate'")
    ex_p.add_argument("record_id", metavar="<id>", help="the record id")
    ex_p.add_argument("--reason", required=True, metavar="<text>", help="why the record must not be used")

    su_p = card_command(
        "supersede", "Mark a record as replaced by another one", write=True, usage="<QID> <id> --by ID",
        description="Set the record's superseded_by: record --by reports the same estimate from the same data,\n"
                    "e.g. the journal paper of a preprint or the final report of an interim one. The record stays\n"
                    "in the card and keeps its review mark, but is no longer used. Records are never deleted.",
        notes="Estimates that only share data (e.g. rows of one table by age group) are not repeats:\n"
              "give them the same data_group instead.",
        examples="episerve pathogen-card supersede Q8256210769484 ev-0012 --by ev-0140")
    su_p.add_argument("record_id", metavar="<id>", help="the record that is replaced")
    su_p.add_argument("--by", required=True, metavar="<id>", help="the record that replaces it")

    in_p = card_command("include", "Use an excluded or superseded record again", write=True, usage="<QID> <id>",
                        description="Remove the record's excluded_reason or superseded_by; it becomes unchecked.")
    in_p.add_argument("record_id", metavar="<id>", help="the record id")

    rv_p = card_command(
        "review", "Mark records as checked against their source", write=True,
        usage="<QID> <id> [<id> ...] [--unchecked] [--base COMMIT]",
        description="Mark records as checked: values, unit, parameter, subtype, location, dates and sample size\n"
                    "agree with the publication. --unchecked takes the mark back.",
        examples="episerve pathogen-card review Q8256210769484 ev-0136 ev-0137")
    rv_p.add_argument("record_ids", metavar="<id>", nargs="+", help="record ids")
    rv_p.add_argument("--unchecked", action="store_true", help="set the records to unchecked instead")
    with_base(rv_p)

    pub_p = card_command("publish", "Publish the card as its next version", write=True, usage="<QID> [--major]",
                         description="Freeze the card as it is now as a version: 1.0 first, then 1.1, or 2.0 with --major.\n"
                                     "A published version never changes; later edits are a draft until you publish again.\n"
                                     "Refused while a record in use (not excluded or superseded) is unchecked.")
    pub_p.add_argument("--major", action="store_true", help="a major update: 1.3 becomes 2.0 (default: 1.4)")
    wd_p = card_command("withdraw", "Mark a published version as not to be used", write=True,
                        usage="<QID> <version> --reason TEXT",
                        description="Withdraw one published version, e.g. when an error was found. It stays readable and\n"
                                    "shows the reason. This cannot be undone; publish a corrected card as a new version.",
                        examples="episerve pathogen-card withdraw Q8256210769484 1.0 --reason 'wrong table'")
    wd_p.add_argument("card_release", metavar="<version>", help="the published version to withdraw, e.g. 1.0")
    wd_p.add_argument("--reason", required=True, metavar="<text>", help="why the version is withdrawn")

    put_p = card_command(
        "put", "Upload a whole edited card", write=True, usage="<QID> <card> --base COMMIT",
        description="Replace the card by an edited copy (see 'export'). The server compares it with the stored\n"
                    "card record by record: records without an id are new, changed records become unchecked,\n"
                    "missing records are refused (exclude them instead); review marks, status and card_version\n"
                    "of the file are ignored.",
        examples="episerve pathogen-card export Q8256210769484 -o card.json\n"
                 "episerve pathogen-card put Q8256210769484 card.json --base <version> --dry-run")
    put_p.add_argument("card", metavar="<card>", help="path to a JSON file")
    with_base(put_p, required=True)

    di_p = card_command(
        "diff", "Show what changed between two versions of a card", usage="<QID> [<from> [<to>]] [--json]",
        description="Print the records that were added, excluded, superseded, included again or changed, with old\n"
                    "and new values, and the changes to the rest of the card's content, such as the notes. Without\n"
                    "versions: the latest published version against the one before it. With one version: that\n"
                    "version against the latest published one. Title, description and licence are not part of a\n"
                    "version and are not compared.",
        examples="episerve pathogen-card diff Q8439371268118\n"
                 "episerve pathogen-card diff Q8439371268118 1.0 1.1\n"
                 "episerve pathogen-card diff Q8439371268118 1.1 working    # what the next version would change")
    di_p.add_argument("from_release", metavar="<from>", nargs="?", help="the older version, e.g. 1.0")
    di_p.add_argument("to_release", metavar="<to>", nargs="?", help="the newer version, e.g. 1.1, or 'working'")
    di_p.add_argument("--json", action="store_true", help="print the answer of the API instead of text")

    hi_p = card_command("history", "Show who changed the card, or one record", usage="<QID> [<id>]",
                        description="List the changes of the card, newest first: version, time, user, operation\n"
                                    "and the records. Needs a login.")
    hi_p.add_argument("record_id", metavar="<id>", nargs="?", help="only the changes of this record")

    pin_p = card_command(
        "pin", "Print what a scenario card needs to pin this card", usage="<QID> [--release VERSION | --commit COMMIT]",
        description="Print {\"qid\", \"commit\", \"version\", \"sha256\"} for pathogen.card of a scenario card: the\n"
                    "latest published version of the card, or the one named by --release. A card that was never\n"
                    "published is pinned at its newest commit without a version, and so is --commit; a scenario\n"
                    "with such a pin cannot be published.",
        notes="A scenario reads the card at exactly this commit; the checksum must match.",
        examples="episerve pathogen-card pin Q8256210769484\n"
                 "episerve --raw pathogen-card pin Q8256210769484 > pin.json")
    pin_p.add_argument("--release", metavar="<version>", help="pin this published version, e.g. 1.0 (default: the latest)")
    pin_p.add_argument("--commit", metavar="<commit>", help="pin this lakeFS commit, without a version")

    # scenario-card
    sc_p = _command(
        sub, "scenario-card", "Read, create and change scenario cards", usage="scenario-card <subcommand> <QID>",
        description="A scenario card describes the start of a simulation: the pathogen with its parameter\n"
                    "values (records of a pinned pathogen card, or set by hand with a source), the population\n"
                    "and the initial state. It is published in versions (1.0, 1.1, 2.0); a card with status 'draft'\nis not a published version.\n\n"
                    "reading (no login):  show, model-parameters, export\n"
                    "changing (login, right 'scenario-cards'):  create, put, update, pdf, pdf-remove, publish, withdraw, history\n\n"
                    "The server validates every change: the card against the spec scenario-card, and against\n"
                    "the pathogen card it pins (read at the pinned commit, checksum compared). An invalid\n"
                    "result is refused and nothing is written. Every change takes --dry-run.",
        notes="Pin a pathogen card with 'episerve pathogen-card pin <QID>'.",
        examples="episerve list scenario-cards --status all\n"
                 "episerve scenario-card show Q2455992909918\n"
                 "episerve scenario-card create card.json --display-name 'Scenario card: ...' --dry-run\n"
                 "episerve scenario-card publish Q2455992909918")
    sc_sub = _subcommands(sc_p, "scenario_command")
    sc_p.set_defaults(_scenario_parser=sc_p)
    show_sc = _command(sc_sub, "show", "Show a scenario card with its validation result",
                       usage="scenario-card show <QID> [--commit COMMIT]",
                       description="Print a scenario card: catalog fields, the document and the validation issues,\n"
                                   "including the check against the pathogen card it pins (read at the pinned\n"
                                   "commit, checksum compared). Exits with 1 when the card is not valid.")
    show_sc.add_argument("qid", metavar="<QID>", help="card id, as printed by 'list scenario-cards'")
    show_sc.add_argument("--commit", metavar="<commit>", help="read the card at this lakeFS commit")
    show_sc.add_argument("--release", metavar="<version>",
                         help="read this published version, e.g. 1.1, or 'working' for the card as it is now "
                              "(default: the latest published version)")

    def sc_command(name, help_, *, usage, description, examples="", qid=True, write=False):
        p = _command(sc_sub, name, help_, usage=f"scenario-card {name} {usage}", description=description,
                     examples=examples)
        if qid:
            p.add_argument("qid", metavar="<QID>", help="card id, as printed by 'list scenario-cards'")
        if write:
            p.add_argument("--dry-run", action="store_true", help="apply and validate the change, but write nothing")
            p.add_argument("--show-card", action="store_true",
                           help="with --dry-run: also print the card and its metadata record as they would be")
        return p

    mp_sc = sc_command("model-parameters", "Show the inputs a scenario gives a compartmental model and its start",
                       usage="<QID> [FORMALISM] [--commit COMMIT]",
                       description="The inputs of a formalism (sir or seir, default seir) as the scenario names them: per\n"
                                   "input a record of the pinned pathogen card or a value set by hand, with its status\n"
                                   "(ready, ready_manual, invalid, missing), warnings and the rates derived from the\n"
                                   "values (beta, sigma, gamma). A record with only a median is used, with a warning.\n"
                                   "'start' gives the population, the fraction in each state and the effectively\n"
                                   "susceptible fraction (from vaccination or protection), and 'not_used' what a\n"
                                   "compartmental model leaves out. Computed on every call.",
                       examples="episerve scenario-card model-parameters Q4681400746424\n"
                                "episerve scenario-card model-parameters Q4681400746424 sir")
    mp_sc.add_argument("formalism", nargs="?", default="seir", metavar="<formalism>", help="sir or seir (default: seir)")
    mp_sc.add_argument("--commit", metavar="<commit>", help="read the card at this lakeFS commit")
    mp_sc.add_argument("--release", metavar="<version>",
                       help="read this published version, e.g. 1.1, or 'working' (default: the latest published version)")

    sc_exp = sc_command("export", "Save a scenario card to a file for editing", usage="<QID> -o FILE [--commit COMMIT]",
                        description="Write the card, as stored now (the catalog may lag behind), to a file and\n"
                                    "print the version it was read at. Edit it, then upload it with\n"
                                    "'put ... --base <version>'.",
                        examples="episerve scenario-card export Q2455992909918 -o card.json")
    sc_exp.add_argument("-o", "--output", required=True, metavar="<file>", help="where to write the card")
    sc_exp.add_argument("--commit", metavar="<commit>", help="read the card at this lakeFS commit (default: the newest)")

    sc_cr = sc_command(
        "create", "Create a scenario card as a draft", qid=False, write=True,
        usage="<card> --display-name TITLE [--description TEXT] [--license ID]",
        description="Create a scenario card. <card> is a JSON file or inline JSON with scenario, pathogen and\n"
                    "population (spec scenario-card; conformsTo, status and card_version are set by the\n"
                    "server). The QID comes from scenario.id; the metadata record is generated.",
        examples="episerve scenario-card create card.json \\\n"
                 "    --display-name 'Scenario card: Delta, one million' --dry-run")
    sc_cr.add_argument("card", metavar="<card>", help="path to a JSON file, or inline JSON")
    sc_cr.add_argument("--display-name", required=True, metavar="<title>", help="the title in the catalog")
    sc_cr.add_argument("--description", metavar="<text>", help="the introduction shown in the catalog")
    sc_cr.add_argument("--license", default="cc-zero", metavar="<id>", help="a catalog licence id (default: cc-zero)")

    sc_put = sc_command("put", "Replace a scenario card by an edited copy", write=True,
                        usage="<QID> <card> --base COMMIT",
                        description="Upload the whole edited card. scenario.id cannot change; status and version\n"
                                    "are set by the server (a new document raises the minor version).",
                        examples="episerve scenario-card put Q2455992909918 card.json --base <version> --dry-run")
    sc_put.add_argument("card", metavar="<card>", help="path to a JSON file, or inline JSON")
    sc_put.add_argument("--base", required=True, metavar="<commit>",
                        help="the version you exported: refuse the change if the card changed since then")

    sc_up = sc_command("update", "Change the title, description or licence of the catalog entry", write=True,
                       usage="<QID> <fields> [--base COMMIT]",
                       description="<fields> is a JSON object with any of display_name, description, license.",
                       examples="episerve scenario-card update Q2455992909918 '{\"description\": \"...\"}'")
    sc_up.add_argument("fields", metavar="<fields>", help="path to a JSON file, or inline JSON")
    sc_up.add_argument("--base", metavar="<commit>", help="refuse the change if the card changed since this version")

    sc_pdf = sc_command(
        "pdf", "Attach a PDF to a scenario card, or replace it", write=True, usage="<QID> <file.pdf> [--title TEXT]",
        description="Store a PDF with the card: a human readable text about the scenario, written elsewhere.\n"
                    "At most 20 MiB. The card names it in scenario.document and the metadata record lists it as a\n"
                    "component. It is informal: not pinned and not compared with the card, so it can drift away\n"
                    "from it; the author keeps the two in step. A new PDF raises the minor version of the card.",
        examples="episerve scenario-card pdf Q2455992909918 report.pdf --title 'Scenario report' --dry-run")
    sc_pdf.add_argument("file", metavar="<file.pdf>", help="the PDF")
    sc_pdf.add_argument("--title", metavar="<text>", help="what the document is called (default: keep the old title)")
    sc_pdf.add_argument("--base", metavar="<commit>", help="refuse the change if the card changed since this version")
    sc_rm = sc_command("pdf-remove", "Remove the PDF of a scenario card", write=True, usage="<QID>",
                       description="Remove the PDF from the card; older versions of the card keep theirs.",
                       examples="episerve scenario-card pdf-remove Q2455992909918")
    sc_rm.add_argument("--base", metavar="<commit>", help="refuse the change if the card changed since this version")
    sc_get = sc_command("pdf-get", "Download the PDF of a scenario card", usage="<QID> -o FILE [--commit COMMIT]",
                        description="Save the PDF of the card (at the version the catalog shows, or at --commit).",
                        examples="episerve scenario-card pdf-get Q2455992909918 -o report.pdf")
    sc_get.add_argument("-o", "--output", required=True, metavar="<file>", help="where to write the PDF")
    sc_get.add_argument("--commit", metavar="<commit>", help="read the card at this lakeFS commit")
    sc_pub = sc_command("publish", "Publish a scenario card as its next version", write=True, usage="<QID> [--major]",
                        description="Freeze the scenario as it is now as a version: 1.0 first, then 1.1, or 2.0 with --major.\n"
                                    "The author decides; there is no review. A pinned pathogen card must be pinned at a\n"
                                    "published version that is not withdrawn (see 'pathogen-card pin').",
                        examples="episerve scenario-card publish Q2455992909918")
    sc_pub.add_argument("--major", action="store_true", help="a major update: 1.3 becomes 2.0 (default: 1.4)")
    sc_wd = sc_command("withdraw", "Mark a published version of a scenario card as not to be used", write=True,
                       usage="<QID> <version> --reason TEXT",
                       description="Withdraw one published version. It stays readable and shows the reason. This cannot be undone.",
                       examples="episerve scenario-card withdraw Q2455992909918 1.0 --reason 'wrong population'")
    sc_wd.add_argument("card_release", metavar="<version>", help="the published version to withdraw, e.g. 1.0")
    sc_wd.add_argument("--reason", required=True, metavar="<text>", help="why the version is withdrawn")
    sc_command("history", "Show who changed a scenario card", usage="<QID>",
               description="List the changes of the card, newest first: version, time, user, operation.\n"
                           "Needs a login.")

    # publication
    pub_p = _command(
        sub, "publication", "Read, add and tag publications", usage="publication <subcommand> ...",
        description="A publication is bibliographic metadata of a paper (title, authors, year, venue, DOI,\n"
                    "abstract) with keywords from a controlled vocabulary. There is no PDF and no status.\n\n"
                    "reading (no login):  list, keywords, show, export\n"
                    "changing (login, right 'publications'):  add, import-doi, set-keywords, put, delete, history\n\n"
                    "The server validates every change against the spec publication; an unknown keyword is\n"
                    "refused with the close matches. Every change takes --dry-run.",
        notes="List the allowed keywords with 'episerve publication keywords'.",
        examples="episerve publication import-doi 10.1016/S0140-6736(20)30183-5 --keyword sars-cov-2\n"
                 "episerve publication add paper.json --dry-run\n"
                 "episerve publication list --keyword forecasting --year 2024")
    pub_sub = _subcommands(pub_p, "publication_command")
    pub_p.set_defaults(_publication_parser=pub_p)

    def pub_command(name, help_, *, usage, description, examples="", qid=False, write=False):
        p = _command(pub_sub, name, help_, usage=f"publication {name} {usage}", description=description,
                     examples=examples)
        if qid:
            p.add_argument("qid", metavar="<QID>", help="publication id, as printed by 'publication list'")
        if write:
            p.add_argument("--dry-run", action="store_true", help="apply and validate the change, but write nothing")
            p.add_argument("--show-record", action="store_true",
                           help="with --dry-run: also print the record and its metadata record as they would be")
        return p

    pub_ls = pub_command("list", "List publications", usage="[--keyword ID]... [--year YEAR] [--text TEXT]",
                         description="List the publications in the catalog. --keyword can be repeated: all must match;\n"
                                     "a broader term also finds the publications tagged with a term below it.",
                         examples="episerve publication list --keyword influenza --keyword forecasting")
    pub_ls.add_argument("--keyword", action="append", metavar="<id>", help="only publications with this keyword")
    pub_ls.add_argument("--year", type=int, metavar="<year>", help="only publications of this year")
    pub_ls.add_argument("--text", metavar="<text>", help="only publications whose title or authors contain this")
    pub_command("keywords", "List the keyword vocabulary", usage="",
                description="Print the controlled keywords: id, English and German label, synonyms, broader term.")
    pub_show = pub_command("show", "Show a publication with its validation result", qid=True,
                           usage="<QID> [--commit COMMIT]",
                           description="Print a publication: catalog fields, the record and the validation issues.\n"
                                       "Exits with 1 when the record is not valid.")
    pub_show.add_argument("--commit", metavar="<commit>",
                          help="read the publication at this lakeFS commit (default: the one the catalog links to)")
    pub_exp = pub_command("export", "Save a publication to a file for editing", qid=True,
                          usage="<QID> -o FILE [--commit COMMIT]",
                          description="Write the record, as stored now (the catalog may lag behind), to a file and print\n"
                                      "the version it was read at. Edit it, then upload it with 'put ... --base <version>'.")
    pub_exp.add_argument("-o", "--output", required=True, metavar="<file>", help="where to write the record")
    pub_exp.add_argument("--commit", metavar="<commit>", help="read the record at this lakeFS commit (default: the newest)")
    pub_add = pub_command(
        "add", "Add a publication from a file", write=True, usage="<file> [--keyword ID]... [--license ID]",
        description="<file> is a JSON file or inline JSON: either the publication block (title, authors, year, ...) or\n"
                    "a whole record with 'publication' and 'keywords'. The QID comes from publication.id; with a DOI the\n"
                    "id is derived from it, so a DOI can be added once. Without an id the server derives one.",
        examples="episerve publication add paper.json --keyword influenza --dry-run")
    pub_add.add_argument("file", metavar="<file>", help="path to a JSON file, or inline JSON")
    pub_add.add_argument("--keyword", action="append", metavar="<id>",
                         help="a keyword id; repeat it (default: the keywords in the file)")
    pub_add.add_argument("--license", default="cc-zero", metavar="<id>", help="a catalog licence id (default: cc-zero)")
    pub_imp = pub_command(
        "import-doi", "Add a publication from its DOI", write=True, usage="<doi> [--keyword ID]... [--license ID]",
        description="Look the DOI up at Crossref and add the publication: title, authors, year, venue, type and\n"
                    "abstract come from there. <doi> may be a https://doi.org/ link. Add keywords now, or later\n"
                    "with 'set-keywords'.",
        examples="episerve publication import-doi 10.1016/S0140-6736(20)30183-5 --keyword sars-cov-2")
    pub_imp.add_argument("doi", metavar="<doi>", help="10.xxxx/yyyy, or a doi.org link")
    pub_imp.add_argument("--keyword", action="append", metavar="<id>", help="a keyword id; repeat it")
    pub_imp.add_argument("--license", default="cc-zero", metavar="<id>", help="a catalog licence id (default: cc-zero)")
    pub_kw = pub_command("set-keywords", "Replace the keywords of a publication", qid=True, write=True,
                         usage="<QID> [<keyword>...] [--base COMMIT]",
                         description="Replace the keywords by the ids given; none removes them all.",
                         examples="episerve publication set-keywords Q8468264104633 influenza forecasting")
    pub_kw.add_argument("keywords", nargs="*", metavar="<keyword>", help="keyword ids (see 'publication keywords')")
    pub_kw.add_argument("--base", metavar="<commit>", help="refuse the change if the publication changed since this version")
    pub_set = pub_command(
        "set", "Change the abstract of a publication", qid=True, write=True,
        usage="<QID> (--abstract TEXT | --abstract-file FILE | --remove-abstract)",
        description="Read the publication, change its abstract and upload it, in one step (the same as export, edit and\n"
                    "put). The change is refused if someone else changed the publication in the meantime.",
        examples="episerve publication set Q9997031519857 --abstract-file abstract.txt --dry-run")
    pub_set_what = pub_set.add_mutually_exclusive_group(required=True)
    pub_set_what.add_argument("--abstract", metavar="<text>", help="the abstract, as text")
    pub_set_what.add_argument("--abstract-file", metavar="<file>", help="read the abstract from a UTF-8 text file")
    pub_set_what.add_argument("--remove-abstract", action="store_true", help="remove the abstract")
    pub_put = pub_command("put", "Replace a publication by an edited copy", qid=True, write=True,
                          usage="<QID> <file> --base COMMIT",
                          description="Upload the whole edited record. publication.id cannot change; the version is\n"
                                      "set by the server.",
                          examples="episerve publication put Q8468264104633 paper.json --base <version> --dry-run")
    pub_put.add_argument("file", metavar="<file>", help="path to a JSON file, or inline JSON")
    pub_put.add_argument("--base", required=True, metavar="<commit>",
                         help="the version you exported: refuse the change if the publication changed since then")
    pub_del = pub_command("delete", "Remove a publication", qid=True, write=True, usage="<QID> [--force]",
                          description="Delete the publication from lakeFS (its history stays) and, with the next sync,\n"
                                      "from the catalog. Refused while catalog entries cite it (a pathogen card cites the\n"
                                      "papers of its records): the answer names them. Remove those citations first, or\n"
                                      "use --force. Run it with --dry-run first.",
                          examples="episerve publication delete Q8468264104633 --dry-run\n"
                                   "episerve publication delete Q8468264104633")
    pub_del.add_argument("--force", action="store_true", help="delete it although catalog entries cite it")
    pub_command("history", "Show who changed a publication", qid=True, usage="<QID>",
                description="List the changes, newest first: version, time, user, operation. Needs a login.")

    # benchmark
    bench_p = _command(
        sub, "benchmark", "Design benchmarks, read leaderboards, add runs", usage="benchmark <subcommand> ...",
        description="A benchmark fixes a series, a test window and a data version; model runs made from it\n"
                    "are scored once and ranked on its leaderboard.\n\n"
                    "typical flow:\n"
                    "  create -> check -> finalize          design (needs a login; a draft is public at once)\n"
                    "  run-spec -> run start                run a model on the pinned data\n"
                    "  add-entry -> leaderboard             score the finished run, read the ranking",
        notes="Reading (list, show, run-spec, leaderboard) needs no login; everything else does.",
        examples="episerve benchmark list\n"
                 "episerve benchmark leaderboard Q1792274309877 --rank-by mae\n"
                 "episerve benchmark add-entry Q1792274309877 Q1788513584728",
    )
    bench_sub = _subcommands(bench_p, "benchmark_command")
    bench_p.set_defaults(_benchmark_parser=bench_p)

    def with_id(name, help_, *, description, examples="", notes="", more=""):
        p = _command(bench_sub, name, help_, usage=f"benchmark {name} <benchmark-id>{more}", description=description,
                     examples=examples, notes=notes)
        p.add_argument("id", type=_benchmark_ref, metavar="<benchmark-id>",
                       help="the benchmark's number (as printed by 'benchmark list' or 'benchmark drafts') or its QID")
        return p

    _command(bench_sub, "list", "List final benchmarks", usage="benchmark list",
             description="List the final benchmarks with their entry counts.")
    _command(bench_sub, "drafts", "List draft benchmarks (needs a token)", usage="benchmark drafts",
             description="List benchmarks that are still drafts, with their QIDs ('qid' is null for a private draft).",
             notes=_LOGIN_NOTE)
    with_id("show", "Show one benchmark", description="Show the definition and state of one benchmark.",
            notes="Drafts are only visible with a token.")

    create_p = _command(
        bench_sub, "create", "Create a draft from a JSON file or inline JSON (needs a token)",
        usage="benchmark create <params>",
        description="Create a draft benchmark. <params> is the path of a JSON file or an inline JSON string.\n"
                    "The draft gets a QID and is public at once: it is listed in the catalog marked [draft],\n"
                    "and its history is permanent, also after 'benchmark delete'.",
        notes=_BENCHMARK_FIELDS + "\n" + _LOGIN_NOTE,
        examples="episerve benchmark create '{\"name\": \"Influenza A+B 2026\", "
                 "\"dataset_qid\": \"Q9493814122238\", \"target_column\": \"viruslast_normalisiert\", "
                 "\"date_column\": \"datum\", \"filter_column\": \"typ\", \"filter_value\": \"Influenza A+B\", "
                 "\"test_start\": \"2026-04-01\", \"test_end\": \"2026-09-30\"}'\n"
                 "episerve benchmark create benchmark.json",
    )
    create_p.add_argument("params", metavar="<params>", help="path to a JSON file, or an inline JSON string")

    update_p = with_id(
        "update", "Change fields of a draft from a JSON file or inline JSON (needs a token)", more=" <params>",
        description="Change fields of a draft. Only the fields in <params> change; null clears an optional field.\n"
                    "Final benchmarks cannot be changed: use 'benchmark copy' to start a new draft.",
        notes=_BENCHMARK_FIELDS + "\n" + _LOGIN_NOTE,
        examples="episerve benchmark update 3 '{\"test_end\": \"2026-08-31\"}'\n"
                 "episerve benchmark update 3 '{\"filter_column\": null, \"filter_value\": null}'",
    )
    update_p.add_argument("params", metavar="<params>", help="path to a JSON file, or an inline JSON string")

    with_id("check", "Check a draft against the current data",
            description="Read the data at the current lakeFS head and report problems (which block finalizing),\n"
                        "warnings, the forecast length and the generated input SQL. Stores nothing.",
            notes=_LOGIN_NOTE)
    with_id("finalize", "Pin the current data commit and make a draft final",
            description="Freeze a draft: pins the current lakeFS commit and makes the benchmark immutable.\n"
                        "Unlike the web designer this does not compare with the commit of an earlier 'check';\n"
                        "it pins whatever the lakeFS head is at that moment.",
            notes=_LOGIN_NOTE)
    with_id("copy", "Copy a benchmark as a new draft",
            description="Create a new draft with the same definition. This is how a final benchmark is changed.\n"
                        "The copy has its own QID and is public at once. A private draft cannot be copied:\n"
                        "its creator publishes it first.",
            notes=_LOGIN_NOTE)
    with_id("publish", "Make a private draft public (permanent)",
            description="Publish a private draft (one whose 'qid' is null): it gets a QID and is listed in the catalog\n"
                        "marked [draft]. Publishing is permanent: its history stays retrievable, also after\n"
                        "'benchmark delete'. Only the draft's creator can publish it.",
            notes=_LOGIN_NOTE)
    with_id("delete", "Delete a draft",
            description="Delete a draft: it is removed from the catalog. The history of a public draft stays\n"
                        "retrievable. Only the draft's creator or an administrator can delete it. A benchmark that\n"
                        "was ever finalized is not deleted: use 'benchmark retire'.",
            notes=_LOGIN_NOTE)
    with_id("retire", "Hide a benchmark from the lists",
            description="Retire a benchmark: it disappears from the lists and takes no new entries,\n"
                        "but its leaderboard stays readable. Retiring a public draft deletes it\n"
                        "(see 'benchmark delete').", notes=_LOGIN_NOTE)
    with_id("run-spec", "Show the generated input file and config to run a model on a final benchmark",
            description="Print what a model run needs to use the benchmark's pinned data: the input URL\n"
                        "(with ?version=<data commit>), the SQL, the file name and the forecast length.\n"
                        "The output has the shape of a model-run request.",
            examples="episerve benchmark run-spec Q1792274309877 > spec.json   # add model_image and the model's own "
                     "config, then run start")

    lb_p = with_id(
        "leaderboard", "Show the ranked leaderboard",
        description="Show the stored ranking of a benchmark. Each model appears once with its best entry\n"
                    "unless --all-runs is given.",
        notes="--rank-by:\n"
              "  mae             mean absolute error (lower is better; default)\n"
              "  rmse            root mean squared error (lower is better)\n"
              "  coverage        share of observations inside the 80% interval (closest to 0.8 is best)\n"
              "  interval_score  width of the 80% interval plus a penalty for misses (lower is better)",
        examples="episerve benchmark leaderboard Q1792274309877\n"
                 "episerve benchmark leaderboard Q1792274309877 --rank-by interval_score --all-runs",
    )
    lb_p.add_argument("--rank-by", choices=["mae", "rmse", "coverage", "interval_score"],
                      default="mae", help="ranking metric (default: mae)")
    lb_p.add_argument("--all-runs", action="store_true", help="every entry instead of each model's best")

    add_p = with_id(
        "add-entry", "Score a finished model run and add it to the leaderboard", more=" <run-QID>",
        description="Score a finished model run against the benchmark and add it to the leaderboard.\n"
                    "The run must have read its input at the benchmark's pinned commit and have succeeded.\n"
                    "It can take up to about an hour after a run finishes until it is known to the catalog.",
        notes="If the run is refused, the reason is printed and nothing is stored.\n" + _LOGIN_NOTE,
        examples="episerve benchmark add-entry Q1792274309877 Q1788513584728",
    )
    add_p.add_argument("run_qid", metavar="<run-QID>", help="the finished model run")
    rm_p = with_id(
        "remove-entry", "Remove an entry from the leaderboard", more=" <entry-id>",
        description="Remove an entry (soft delete). Add the run again to recompute its scores.",
        notes=_LOGIN_NOTE,
    )
    rm_p.add_argument("entry_id", type=int, metavar="<entry-id>", help="entry id, as shown in 'benchmark leaderboard'")

    return parser


def main():
    _print_banner()
    parser = _build_parser()
    if len(sys.argv) == 1:
        _print_short_help(parser)
        sys.exit(0)
    args = parser.parse_args()
    if args.cli_version:
        sys.exit(_run_cli_version())
    if args.command is None:
        parser.error("a command is required")
    _maybe_announce_update(args)

    dispatch = {
        "login":              cmd_login,
        "health":             cmd_health,
        "list":               cmd_list,
        "check-config":       cmd_check_config,
        "validate":           cmd_validate,
        "pathogen-card":      cmd_pathogen_card,
        "scenario-card":      cmd_scenario_card,
        "publication":        cmd_publication,
        "benchmark":          cmd_benchmark,
    }

    try:
        if args.command == "run":
            if args.run_command is None:
                args._run_parser.print_help(sys.stderr)
                sys.exit(0)
            {"start": cmd_run_start, "write-config": cmd_run_write_config, "show": cmd_run_show}[args.run_command](args)
        elif args.command == "item":
            if args.item_command is None:
                args._item_parser.print_help(sys.stderr)
                sys.exit(0)
            {
                "show":             cmd_item_show,
                "list-components":  cmd_item_list_components,
                "download":         cmd_item_download,
            }[args.item_command](args)
        else:
            dispatch[args.command](args)
    except httpx.HTTPStatusError as exc:
        print(f"HTTP {exc.response.status_code}: {exc.response.text}", file=sys.stderr)
        sys.exit(1)
    except httpx.RequestError as exc:
        print(f"Connection error: {exc}", file=sys.stderr)
        print(
            "\nHint: create a .env file in the current directory with:\n"
            "  EPISERVE_API_URL=https://my-api-server\n"
            "  EPISERVE_CKAN_URL=https://my-ckan-server\n"
            "  EPISERVE_DOIP_URL=https://my-doip-server\n"
            "  EPISERVE_API_KEY=",
            file=sys.stderr,
        )
        sys.exit(1)
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
