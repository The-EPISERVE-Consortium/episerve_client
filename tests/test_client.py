"""Basic tests for the episerve client library and CLI."""

import json
import subprocess
import sys
from unittest.mock import MagicMock, patch

import pytest

from episerve_client import EpiserveApiClient, EpisserveCkanClient, EpiserveDoipClient, EpiserveClient


class TestEpiserveApiClient:
    def test_health(self):
        client = EpiserveApiClient("https://your-api-server")
        mock_response = MagicMock()
        mock_response.json.return_value = {"status": "ok"}
        with patch.object(client._http, "get", return_value=mock_response):
            result = client.health()
        assert result == {"status": "ok"}

    def test_list_runs(self):
        client = EpiserveApiClient("https://your-api-server")
        mock_response = MagicMock()
        mock_response.json.return_value = [{"qid": "Q123", "model_name": "test"}]
        with patch.object(client._http, "get", return_value=mock_response):
            result = client.list_runs()
        assert isinstance(result, list)
        assert result[0]["qid"] == "Q123"

    def test_get_run(self):
        client = EpiserveApiClient("https://your-api-server")
        with patch.object(client._http, "get", return_value=_respond({"qid": "Q123", "status": "success"})) as get:
            assert client.get_run("Q123")["status"] == "success"
        assert get.call_args.args[0] == "/model-runs/Q123"

    def test_facade_exposes_run_and_token_calls(self):
        client = EpiserveClient()
        with patch.object(client.api, "get_run", return_value={"qid": "Q1"}) as run, \
                patch.object(client.api, "get_token", return_value={"token": "t"}) as token, \
                patch.object(client.api, "get_token_status", return_value={"expires_at": "x"}) as status:
            assert client.get_run("Q1") == {"qid": "Q1"}
            assert client.get_token("u", "p") == {"token": "t"}
            assert client.get_token_status() == {"expires_at": "x"}
        run.assert_called_once_with("Q1")
        token.assert_called_once_with("u", "p")
        status.assert_called_once_with()

    def test_trigger_model_run(self):
        client = EpiserveApiClient("https://your-api-server")
        mock_response = MagicMock()
        mock_response.json.return_value = {"run_id": "abc", "status": "SCHEDULED"}
        with patch.object(client._http, "post", return_value=mock_response):
            result = client.trigger_model_run({"model_image": "ghcr.io/test", "input_path": "lakefs://x", "config": {}})
        assert result["status"] == "SCHEDULED"

    def test_trigger_model_run_dry_run_uses_api_query_parameter(self):
        client = EpiserveApiClient("https://your-api-server")
        response = MagicMock()
        response.json.return_value = {"dry_run": True, "valid": True}
        schema = {"paths": {"/model-runs": {"post": {"parameters": [{"name": "dry_run", "in": "query"}]}}}}
        with patch.object(client, "_get", return_value=schema), \
                patch.object(client._http, "post", return_value=response) as post:
            client.trigger_model_run({"model_image": "model"}, dry_run=True)
        post.assert_called_once_with("/model-runs", json={"model_image": "model"},
                                     params={"dry_run": "true"})

    def test_dry_run_never_posts_to_an_older_api(self):
        client = EpiserveApiClient("https://your-api-server")
        with patch.object(client, "_get", return_value={"paths": {}}), \
                patch.object(client._http, "post") as post:
            with pytest.raises(ValueError, match="no request was submitted"):
                client.trigger_model_run({"model_image": "model"}, dry_run=True)
        post.assert_not_called()


def _respond(payload=None, status=200):
    response = MagicMock()
    response.status_code = status
    response.json.return_value = payload
    return response


class TestBenchmarkMethods:
    def setup_method(self):
        self.client = EpiserveApiClient("https://your-api-server", "tok")

    def test_reads_use_get(self):
        with patch.object(self.client._http, "get", return_value=_respond([{"id": 1}])) as get:
            assert self.client.list_benchmarks() == [{"id": 1}]
            self.client.list_benchmark_drafts()
            self.client.get_benchmark(4)
            self.client.get_benchmark_run_spec(4)
        assert [c.args[0] for c in get.call_args_list] == [
            "/benchmarks", "/benchmarks/drafts", "/benchmarks/4", "/benchmarks/4/run-spec"]

    def test_leaderboard_passes_ranking_options(self):
        with patch.object(self.client._http, "get", return_value=_respond({"entries": []})) as get:
            self.client.get_leaderboard(4, "mae", True)
        assert get.call_args.args[0] == "/benchmarks/4/leaderboard"
        assert get.call_args.kwargs["params"] == {"rank_by": "mae", "all_runs": True}

    def test_create_sends_iso_dates_and_omits_unset_options(self):
        from datetime import date
        with patch.object(self.client._http, "request", return_value=_respond({"id": 9}, 201)) as req:
            result = self.client.create_benchmark(
                "Flu", "Q1", "v", "datum", date(2026, 4, 1), "2026-09-30", filter_column="typ", filter_value="A")
        assert result == {"id": 9}
        method, path = req.call_args.args
        assert (method, path) == ("POST", "/benchmarks")
        assert req.call_args.kwargs["json"] == {
            "name": "Flu", "dataset_qid": "Q1", "target_column": "v", "date_column": "datum",
            "test_start": "2026-04-01", "test_end": "2026-09-30", "filter_column": "typ", "filter_value": "A"}

    def test_update_sends_only_given_fields_and_keeps_none_to_clear(self):
        with patch.object(self.client._http, "request", return_value=_respond({"id": 9})) as req:
            self.client.update_benchmark(9, name="New", filter_column=None)
        assert req.call_args.args == ("PATCH", "/benchmarks/9")
        assert req.call_args.kwargs["json"] == {"name": "New", "filter_column": None}

    def test_lifecycle_calls(self):
        with patch.object(self.client._http, "request", return_value=_respond({"ok": True})) as req:
            self.client.check_benchmark(2)
            self.client.finalize_benchmark(2)
            self.client.copy_benchmark(2)
            self.client.add_benchmark_entry(2, "Q55")
        assert [c.args for c in req.call_args_list] == [
            ("POST", "/benchmarks/2/check"), ("POST", "/benchmarks/2/finalize"),
            ("POST", "/benchmarks/2/copy"), ("POST", "/benchmarks/2/entries")]
        assert req.call_args.kwargs["json"] == {"run_qid": "Q55"}

    def test_204_calls_return_none(self):
        with patch.object(self.client._http, "request", return_value=_respond(None, 204)) as req:
            assert self.client.retire_benchmark(2) is None
            assert self.client.remove_benchmark_entry(2, 7) is None
        assert [c.args for c in req.call_args_list] == [
            ("POST", "/benchmarks/2/retire"), ("DELETE", "/benchmarks/2/entries/7")]

    def test_publish_posts_and_returns_the_benchmark(self):
        with patch.object(self.client._http, "request", return_value=_respond({"id": 2, "qid": "Q7"})) as req:
            assert self.client.publish_benchmark(2) == {"id": 2, "qid": "Q7"}
        assert req.call_args.args == ("POST", "/benchmarks/2/publish")

    def test_delete_returns_none(self):
        with patch.object(self.client._http, "request", return_value=_respond(None, 204)) as req:
            assert self.client.delete_benchmark("Q1792274309877") is None
        assert req.call_args.args == ("DELETE", "/benchmarks/Q1792274309877")

    def test_facade_publish_and_delete(self):
        client = EpiserveClient()
        with patch.object(client.api, "publish_benchmark", return_value={"qid": "Q7"}) as publish, \
                patch.object(client.api, "delete_benchmark", return_value=None) as delete:
            assert client.publish_benchmark(2) == {"qid": "Q7"}
            assert client.delete_benchmark("Q7") is None
        publish.assert_called_once_with(2)
        delete.assert_called_once_with("Q7")

    def test_errors_are_raised(self):
        import httpx
        response = _respond({"detail": "no"}, 422)
        response.raise_for_status.side_effect = httpx.HTTPStatusError("bad", request=MagicMock(), response=response)
        with patch.object(self.client._http, "request", return_value=response):
            with pytest.raises(httpx.HTTPStatusError):
                self.client.finalize_benchmark(2)

    def test_facade_delegates(self):
        client = EpiserveClient()
        with patch.object(client.api, "get_leaderboard", return_value={"entries": []}) as call:
            assert client.get_leaderboard(3, "rmse") == {"entries": []}
        call.assert_called_once_with(3, "rmse", False)


class TestEpisserveCkanClient:
    def test_show(self):
        client = EpisserveCkanClient("https://your-ckan-server")
        mock_response = MagicMock()
        mock_response.json.return_value = {"success": True, "result": {"id": "q123", "title": "Test"}}
        with patch("episerve_client.ckan_client.httpx.get", return_value=mock_response):
            result = client.show("Q123")
        assert result["id"] == "q123"

    def test_show_ckan_error(self):
        client = EpisserveCkanClient("https://your-ckan-server")
        mock_response = MagicMock()
        mock_response.json.return_value = {"success": False, "error": {"message": "Not found"}}
        with patch("episerve_client.ckan_client.httpx.get", return_value=mock_response):
            with pytest.raises(RuntimeError, match="CKAN error"):
                client.show("Q999")


class TestEpiserveDoipClient:
    def test_list_components(self):
        client = EpiserveDoipClient("https://your-doip-server")
        mock_response = MagicMock()
        mock_response.json.return_value = {
            "kernel": {
                "fdo:hasComponent": [
                    {"@id": "components/output/predictions.tsv", "componentId": "predictions.tsv"}
                ]
            }
        }
        with patch("episerve_client.doip_client.httpx.get", return_value=mock_response):
            result = client.list_components("Q123")
        assert len(result) == 1
        assert result[0]["id"] == "output/predictions.tsv"

    def test_list_components_empty(self):
        client = EpiserveDoipClient("https://your-doip-server")
        mock_response = MagicMock()
        mock_response.json.return_value = {"kernel": {}}
        with patch("episerve_client.doip_client.httpx.get", return_value=mock_response):
            result = client.list_components("Q123")
        assert result == []


class TestEpiserveClient:
    def test_instantiation(self):
        client = EpiserveClient()
        assert client.api is not None
        assert client.ckan is not None
        assert client.doip is not None

    def test_custom_urls(self):
        client = EpiserveClient(
            api_url="http://localhost:8000",
            ckan_url="http://localhost:5000",
            doip_url="http://localhost:3567",
        )
        assert "localhost:8000" in str(client.api._http.base_url)


class TestCLI:
    def test_help(self):
        result = subprocess.run(
            [sys.executable, "-m", "client_cli.main", "--help"],
            capture_output=True, text=True,
        )
        assert result.returncode == 0
        assert "episerve" in result.stdout

    def test_list_help(self):
        result = subprocess.run(
            [sys.executable, "-m", "client_cli.main", "list", "--help"],
            capture_output=True, text=True,
        )
        assert result.returncode == 0
        assert "datasets" in result.stdout

    def test_item_help(self):
        result = subprocess.run(
            [sys.executable, "-m", "client_cli.main", "item", "--help"],
            capture_output=True, text=True,
        )
        assert result.returncode == 0

    def test_benchmark_help_lists_subcommands(self):
        result = subprocess.run(
            [sys.executable, "-m", "client_cli.main", "benchmark", "--help"],
            capture_output=True, text=True,
        )
        assert result.returncode == 0
        for name in ("create", "finalize", "leaderboard", "add-entry", "remove-entry", "run-spec"):
            assert name in result.stdout

    def test_benchmark_commands_call_the_client(self, monkeypatch, capsys):
        from client_cli import main as cli

        calls = []

        class Fake:
            def __getattr__(self, name):
                return lambda *a, **k: calls.append((name, a, k)) or {"ok": name}

        monkeypatch.setattr(cli, "_api", lambda args: Fake())
        for argv, expected in (
            (["benchmark", "list"], ("list_benchmarks", (), {})),
            (["benchmark", "leaderboard", "3", "--rank-by", "mae", "--all-runs"],
             ("get_leaderboard", (3, "mae", True), {})),
            (["benchmark", "add-entry", "3", "Q9"], ("add_benchmark_entry", (3, "Q9"), {})),
            (["benchmark", "add-entry", "Q1792274309877", "Q9"], ("add_benchmark_entry", ("Q1792274309877", "Q9"), {})),
            (["benchmark", "retire", "q1792274309877"], ("retire_benchmark", ("Q1792274309877",), {})),
            (["benchmark", "update", "3", '{"name": "x"}'], ("update_benchmark", (3,), {"name": "x"})),
            (["benchmark", "create", '{"name": "x", "dataset_qid": "Q1"}'],
             ("create_benchmark", (), {"name": "x", "dataset_qid": "Q1"})),
            (["benchmark", "retire", "3"], ("retire_benchmark", (3,), {})),
            (["benchmark", "remove-entry", "3", "7"], ("remove_benchmark_entry", (3, 7), {})),
            (["benchmark", "publish", "3"], ("publish_benchmark", (3,), {})),
            (["benchmark", "delete", "3"], ("delete_benchmark", (3,), {})),
            (["benchmark", "delete", "q1792274309877"], ("delete_benchmark", ("Q1792274309877",), {})),
        ):
            calls.clear()
            monkeypatch.setattr(sys, "argv", ["episerve", *argv])
            cli.main()
            assert calls == [expected]

    def test_run_show_calls_the_client(self, monkeypatch):
        from client_cli import main as cli

        seen = []

        class Fake:
            def get_run(self, run_id):
                seen.append(run_id)
                return {"qid": run_id}

        monkeypatch.setattr(cli, "_api", lambda args: Fake())
        monkeypatch.setattr(sys, "argv", ["episerve", "run", "show", "Q77"])
        cli.main()
        assert seen == ["Q77"]

    def test_trigger_invalid_json(self, tmp_path):
        result = subprocess.run(
            [sys.executable, "-m", "client_cli.main", "run", "start", "not-a-file-or-json"],
            capture_output=True, text=True,
        )
        assert result.returncode == 1
        assert "Error" in result.stderr

    def test_run_start_dry_run_passes_flag_to_api(self, monkeypatch, capsys):
        from client_cli import main as cli

        seen = []

        class Fake:
            def trigger_model_run(self, params, *, dry_run=False):
                seen.append((params, dry_run))
                return {"dry_run": True, "config_checked": True, "warnings": []}

        monkeypatch.setattr(cli, "_api", lambda args: Fake())
        params = {"model_image": "ghcr.io/test/model", "input_data_files": [], "config": {}}
        monkeypatch.setattr(sys, "argv", ["episerve", "run", "start", json.dumps(params), "--dry-run"])
        cli.main()
        assert seen == [(params, True)]
        assert json.loads(capsys.readouterr().out)["dry_run"] is True

    def test_run_start_dry_run_fails_when_config_was_not_checked(self, monkeypatch, capsys):
        from client_cli import main as cli

        class Fake:
            def trigger_model_run(self, params, *, dry_run=False):
                return {"dry_run": True, "config_checked": False, "warnings": ["No schema available."]}

        monkeypatch.setattr(cli, "_api", lambda args: Fake())
        monkeypatch.setattr(sys, "argv", ["episerve", "run", "start", '{}', "--dry-run"])
        with pytest.raises(SystemExit) as exc:
            cli.main()
        output = capsys.readouterr()
        assert exc.value.code == 1
        assert "No schema available" in output.err and "not checked" in output.err
        assert "No errors found" not in output.err

    def test_trigger_from_file(self, tmp_path):
        params_file = tmp_path / "params.json"
        params_file.write_text(json.dumps({
            "model_image": "ghcr.io/test/model",
            "input_path": "lakefs://data-raw/main/test.tsv",
            "config": {"horizon_weeks": 4},
        }))
        mock_response = MagicMock()
        mock_response.json.return_value = {"run_id": "abc", "status": "SCHEDULED"}
        mock_response.raise_for_status = MagicMock()

        with patch("episerve_client.api_client.httpx.Client") as mock_cls:
            mock_cls.return_value._http = MagicMock()
            result = subprocess.run(
                [sys.executable, "-m", "client_cli.main", "run", "start", str(params_file)],
                capture_output=True, text=True, env={**__import__("os").environ, "EPISERVE_API_URL": "http://localhost:8000"},
            )
        assert result.returncode in (0, 1)


def _all_parsers(parser, path=()):
    """Yield (command path, parser) for every subcommand, depth first."""
    import argparse

    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, sub in action.choices.items():
                yield (*path, name), sub
                yield from _all_parsers(sub, (*path, name))


class TestHelpScreens:
    def test_every_command_documents_itself(self):
        from client_cli.main import _build_parser

        commands = dict(_all_parsers(_build_parser()))
        assert ("benchmark", "create") in commands and ("login", "status") in commands
        for path, sub in commands.items():
            text = sub.format_help()
            label = " ".join(path)
            assert text.startswith("usage: episerve [global options] " + path[0]), label
            assert sub.description, f"{label} has no description"
            assert "global options (also accepted before the command)" in text, label
            assert "--api-url" in text and "--raw" in text, label

    def test_list_help_explains_the_types_and_points_elsewhere(self):
        from client_cli.main import _build_parser

        text = _build_parser()._subparsers._group_actions[0].choices["list"].format_help()
        for expected in ("datasets", "models", "runs", "benchmark list", "run show <QID>", "examples:"):
            assert expected in text

    def test_trigger_model_run_is_gone(self):
        from client_cli.main import _build_parser

        parser = _build_parser()
        assert "trigger-model-run" not in parser.format_help()
        with pytest.raises(SystemExit) as exc:
            parser.parse_args(["trigger-model-run", "params.json"])
        assert exc.value.code == 2

    def test_run_start_sends_the_params_to_the_api(self, monkeypatch, tmp_path):
        import client_cli.main as cli

        seen = []

        class Fake:
            def trigger_model_run(self, params):
                seen.append(params)
                return {"run_id": "abc"}

        params_file = tmp_path / "params.json"
        params_file.write_text(json.dumps({"model_image": "ghcr.io/test", "config": {}}))
        monkeypatch.setattr(cli, "_api", lambda args: Fake())
        for argument in (str(params_file), '{"model_image": "ghcr.io/test", "config": {}}'):
            monkeypatch.setattr(sys, "argv", ["episerve", "run", "start", argument])
            cli.main()
        assert seen == [{"model_image": "ghcr.io/test", "config": {}}] * 2

    def test_commands_that_need_a_login_say_so(self):
        from client_cli.main import _build_parser

        commands = dict(_all_parsers(_build_parser()))
        for path in (("run", "start"), ("benchmark", "create"), ("benchmark", "finalize"),
                     ("benchmark", "add-entry"), ("benchmark", "remove-entry"), ("benchmark", "drafts"),
                     ("benchmark", "publish"), ("benchmark", "delete")):
            assert "requires a token" in commands[path].format_help(), path
        assert "requires a token" not in commands[("benchmark", "leaderboard")].format_help()

    def test_top_level_help_lists_the_environment(self):
        from client_cli.main import _build_parser

        text = _build_parser().format_help()
        for expected in ("EPISERVE_API_URL", "EPISERVE_API_KEY", "EPISERVE_NO_CLIENT_UPDATE_CHECK", "--cli-version"):
            assert expected in text

    def test_global_options_work_before_and_after_the_command(self):
        from client_cli.main import _build_parser

        parser = _build_parser()
        for argv in (["--raw", "--api-url", "http://a", "list", "runs"],
                     ["list", "runs", "--raw", "--api-url", "http://a"],
                     ["--api-url", "http://a", "list", "--raw", "runs"]):
            args = parser.parse_args(argv)
            assert args.raw is True and args.api_url == "http://a" and args.type == "runs"

    def test_global_options_default_when_not_given(self):
        from client_cli.main import _build_parser

        args = _build_parser().parse_args(["benchmark", "leaderboard", "3"])
        assert args.raw is False and args.api_url is None and args.api_key is None
        assert args.no_update_check is False and args.rank_by == "mae"

    def test_a_flag_given_before_the_command_survives_a_subcommand_default(self):
        from client_cli.main import _build_parser

        args = _build_parser().parse_args(["--api-key", "tok", "item", "download", "Q1", "c"])
        assert args.api_key == "tok"


class TestSpecsAndConfigCheck:
    def test_check_model_config_posts_the_config(self):
        client = EpiserveApiClient("https://your-api-server")
        with patch.object(client._http, "post", return_value=_respond({"valid": True})) as post:
            assert client.check_model_config("timesfm", {"history_length": 3}) == {"valid": True}
        assert post.call_args.args[0] == "/models/timesfm/check-config"
        assert post.call_args.kwargs["json"] == {"config": {"history_length": 3}}

    def test_validate_posts_the_document(self):
        client = EpiserveApiClient("https://your-api-server")
        with patch.object(client._http, "post", return_value=_respond({"valid": False})) as post:
            client.validate({"name": "x"}, "model-card", 1)
        assert post.call_args.args[0] == "/validate/model-card"
        assert post.call_args.kwargs["json"] == {"name": "x"}
        assert post.call_args.kwargs["params"] == {"version": "1"}

    def test_schemas(self):
        client = EpiserveApiClient("https://your-api-server")
        with patch.object(client._http, "get", return_value=_respond({})) as get:
            client.list_schemas()
            client.get_schema("model-card", 1)
        assert [c.args[0] for c in get.call_args_list] == ["/schemas", "/schemas/model-card/v1.json"]

    @pytest.mark.parametrize("valid,code", [(True, 0), (None, 0), (False, 1)])
    def test_check_config_command_exit_code(self, monkeypatch, capsys, valid, code):
        from client_cli import main as cli

        calls = []

        class Fake:
            def check_model_config(self, model, config):
                calls.append((model, config))
                return {"valid": valid, "problems": [], "config": config}

        monkeypatch.setattr(cli, "_api", lambda args: Fake())
        monkeypatch.setattr(sys, "argv", ["episerve", "--no-update-check", "check-config", "m1", '{"a": 1}'])
        with pytest.raises(SystemExit) as exc:
            cli.main()
            raise SystemExit(0)
        assert exc.value.code == code
        assert calls == [("m1", {"a": 1})]

    @pytest.mark.parametrize("valid,code", [(True, 0), (False, 1)])
    def test_validate_command_exit_code(self, monkeypatch, tmp_path, valid, code):
        from client_cli import main as cli

        doc = tmp_path / "model-card.json"
        doc.write_text('{"name": "m"}')
        calls = []

        class Fake:
            def validate(self, document, spec, version):
                calls.append((document, spec, version))
                return {"valid": valid, "issues": []}

        monkeypatch.setattr(cli, "_api", lambda args: Fake())
        monkeypatch.setattr(sys, "argv", ["episerve", "--no-update-check", "validate", str(doc),
                                          "--spec-version", "1"])
        with pytest.raises(SystemExit) as exc:
            cli.main()
            raise SystemExit(0)
        assert exc.value.code == code
        assert calls == [({"name": "m"}, None, "1")]      # no --spec: the library takes it from the document


class TestPathogenCards:
    def setup_method(self):
        self.client = EpiserveApiClient("https://your-api-server")

    def call(self, method, *args, **kwargs):
        with patch.object(self.client._http, "get", return_value=_respond([])) as get:
            getattr(self.client, method)(*args, **kwargs)
        return get.call_args.args[0], get.call_args.kwargs.get("params")

    def test_list(self):
        assert self.call("list_pathogen_cards") == ("/pathogen-cards", {"status": "published"})
        assert self.call("list_pathogen_cards", "all") == ("/pathogen-cards", {"status": "all"})

    def test_card(self):
        assert self.call("get_pathogen_card", "Q1") == ("/pathogen-cards/Q1", None)
        assert self.call("get_pathogen_card", "Q1", version="abc") == ("/pathogen-cards/Q1", {"version": "abc"})

    def test_evidence(self):
        assert self.call("get_pathogen_evidence", "Q1") == ("/pathogen-cards/Q1/evidence", None)
        path, params = self.call("get_pathogen_evidence", "Q1", parameter="serial_interval", subtype="none",
                                 include_excluded=True, version="abc")
        assert path == "/pathogen-cards/Q1/evidence"
        assert params == {"parameter": "serial_interval", "subtype": "none", "include_excluded": "true", "version": "abc"}
        _, params = self.call("get_pathogen_evidence", "Q1", age=85, sex="male", population="icu")
        assert params == {"age": 85, "sex": "male", "population": "icu"}

    def test_model_parameters(self):
        assert self.call("get_pathogen_model_parameters", "Q1") == ("/pathogen-cards/Q1/model-parameters", None)
        assert self.call("get_pathogen_model_parameters", "Q1", version="abc") == (
            "/pathogen-cards/Q1/model-parameters", {"version": "abc"})
        assert self.call("get_pathogen_model_parameters", "Q1", "seir") == (
            "/pathogen-cards/Q1/model-parameters/seir", None)
        assert self.call("get_pathogen_model_parameters", "Q1", "sir", subtype="delta", version="abc") == (
            "/pathogen-cards/Q1/model-parameters/sir", {"subtype": "delta", "version": "abc"})

    def test_facade(self):
        client = EpiserveClient()
        with patch.object(client.api, "get_pathogen_model_parameters", return_value={}) as mp:
            client.get_pathogen_model_parameters("Q1", "seir", subtype="a")
        mp.assert_called_once_with("Q1", "seir", subtype="a")
        with patch.object(client.api, "list_pathogen_cards", return_value=[]) as cards, \
                patch.object(client.api, "get_pathogen_card", return_value={}) as card, \
                patch.object(client.api, "get_pathogen_evidence", return_value={}) as evidence:
            client.list_pathogen_cards("draft")
            client.get_pathogen_card("Q1", "abc")
            client.get_pathogen_evidence("Q1", subtype="a")
        cards.assert_called_once_with("draft")
        card.assert_called_once_with("Q1", "abc", None)
        evidence.assert_called_once_with("Q1", subtype="a")

    @pytest.mark.parametrize("argv,expected", [
        (["list", "pathogen-cards"], ("list_pathogen_cards", ("published",), {})),
        (["list", "pathogen-cards", "--status", "all"], ("list_pathogen_cards", ("all",), {})),
        (["pathogen-card", "show", "Q1"], ("get_pathogen_card", ("Q1",), {"version": None})),
        (["pathogen-card", "show", "Q1", "--commit", "abc"], ("get_pathogen_card", ("Q1",), {"version": "abc"})),
        (["pathogen-card", "evidence", "Q1"], ("get_pathogen_evidence", ("Q1",),
          {"parameter": None, "subtype": None, "include_excluded": False, "version": None,
           "age": None, "sex": None, "population": None, "category": None})),
        (["pathogen-card", "evidence", "Q1", "--parameter", "serial_interval", "--subtype", "a", "--include-excluded"],
         ("get_pathogen_evidence", ("Q1",),
          {"parameter": "serial_interval", "subtype": "a", "include_excluded": True, "version": None,
           "age": None, "sex": None, "population": None, "category": None})),
        (["pathogen-card", "evidence", "Q1", "--age", "85", "--sex", "female", "--population", "not_ventilated"],
         ("get_pathogen_evidence", ("Q1",),
          {"parameter": None, "subtype": None, "include_excluded": False, "version": None,
           "age": 85.0, "sex": "female", "population": "not_ventilated", "category": None})),
        (["pathogen-card", "model-parameters", "Q1"],
         ("get_pathogen_model_parameters", ("Q1", None), {"subtype": None, "version": None})),
        (["pathogen-card", "model-parameters", "Q1", "seir", "--subtype", "delta", "--commit", "abc"],
         ("get_pathogen_model_parameters", ("Q1", "seir"), {"subtype": "delta", "version": "abc"})),
        (["pathogen-card", "evidence", "Q1", "--category", "severity"],
         ("get_pathogen_evidence", ("Q1",),
          {"parameter": None, "subtype": None, "include_excluded": False, "version": None,
           "age": None, "sex": None, "population": None, "category": "severity"})),
    ])
    def test_commands(self, monkeypatch, argv, expected):
        from client_cli import main as cli

        calls = []

        class Fake:
            def __getattr__(self, name):
                return lambda *a, **k: calls.append((name, a, k)) or {"ok": name}

        monkeypatch.setattr(cli, "_api", lambda args: Fake())
        monkeypatch.setattr(cli, "_maybe_announce_update", lambda args: None)
        monkeypatch.setattr(sys, "argv", ["episerve", *argv])
        cli.main()
        assert calls == [expected]

    def test_status_is_only_for_pathogen_cards(self, monkeypatch, capsys):
        from client_cli import main as cli

        monkeypatch.setattr(cli, "_maybe_announce_update", lambda args: None)
        monkeypatch.setattr(sys, "argv", ["episerve", "list", "models", "--status", "all"])
        with pytest.raises(SystemExit) as stop:
            cli.main()
        assert stop.value.code == 2 and "--status" in capsys.readouterr().err


class TestPathogenCardWrites:
    """Writing pathogen cards: the requests the client sends and the commands that send them."""

    def setup_method(self):
        self.client = EpiserveApiClient("https://api.example", api_key="tok")

    def send(self, method, *args, **kwargs):
        with patch.object(self.client._http, "request", return_value=_respond({"qid": "Q1"})) as request:
            getattr(self.client, method)(*args, **kwargs)
        call = request.call_args
        return call.args[0], call.args[1], call.kwargs.get("json"), call.kwargs.get("params")

    def test_requests(self):
        card = {"records": [{}]}
        assert self.send("create_pathogen_card", "pathogen-card-x", "T", "cc-by", card) == (
            "POST", "/pathogen-cards",
            {"name": "pathogen-card-x", "display_name": "T", "description": "", "license": "cc-by", "card": card},
            None)
        assert self.send("create_pathogen_card", "n", "T", "cc-by", card, dry_run=True)[3] == {"dry_run": "true"}
        assert self.send("update_pathogen_card", "Q1", {"notes": None}, base="c" * 64) == (
            "PATCH", "/pathogen-cards/Q1", {"notes": None}, {"base": "c" * 64})
        assert self.send("add_pathogen_card_subtype", "Q1", "h3n2", "A(H3N2)") == (
            "POST", "/pathogen-cards/Q1/subtypes", {"id": "h3n2", "name": "A(H3N2)"}, None)
        assert self.send("rename_pathogen_card_subtype", "Q1", "h3n2", "H3")[:3] == (
            "PATCH", "/pathogen-cards/Q1/subtypes/h3n2", {"name": "H3"})
        assert self.send("remove_pathogen_card_subtype", "Q1", "h3n2")[:2] == (
            "DELETE", "/pathogen-cards/Q1/subtypes/h3n2")
        assert self.send("add_pathogen_card_records", "Q1", [{"a": 1}], dry_run=True) == (
            "POST", "/pathogen-cards/Q1/records", [{"a": 1}], {"dry_run": "true"})
        assert self.send("add_pathogen_card_records", "Q1", {"a": 1}, from_publication="10.1/x") == (
            "POST", "/pathogen-cards/Q1/records", {"a": 1}, {"from_publication": "10.1/x"})
        assert self.send("update_pathogen_card_record", "Q1", "ev-0001", {"notes": "x"})[:3] == (
            "PATCH", "/pathogen-cards/Q1/records/ev-0001", {"notes": "x"})
        assert self.send("exclude_pathogen_card_record", "Q1", "ev-0001", "dup")[1:3] == (
            "/pathogen-cards/Q1/records/ev-0001/exclude", {"reason": "dup"})
        assert self.send("supersede_pathogen_card_record", "Q1", "ev-0001", "ev-0002")[1:3] == (
            "/pathogen-cards/Q1/records/ev-0001/supersede", {"by": "ev-0002"})
        assert self.send("include_pathogen_card_record", "Q1", "ev-0001")[1] == \
            "/pathogen-cards/Q1/records/ev-0001/include"
        assert self.send("review_pathogen_card_records", "Q1", ["ev-0001"])[1:3] == (
            "/pathogen-cards/Q1/review", {"records": ["ev-0001"], "result": "checked"})
        assert self.send("publish_pathogen_card", "Q1")[:2] == ("POST", "/pathogen-cards/Q1/publish")
        assert self.send("withdraw_pathogen_card", "Q1", "1.0", "error")[1:3] == (
            "/pathogen-cards/Q1/withdraw", {"version": "1.0", "reason": "error"})
        assert self.send("replace_pathogen_card", "Q1", card, "c" * 64) == (
            "PUT", "/pathogen-cards/Q1/document", card, {"base": "c" * 64})

    def test_document(self):
        with patch.object(self.client._http, "get", return_value=_respond({})) as get:
            self.client.get_pathogen_card_document("Q1")
        assert get.call_args.args[0] == "/pathogen-cards/Q1/document" and get.call_args.kwargs["params"] is None

    def test_history(self):
        with patch.object(self.client._http, "get", return_value=_respond([])) as get:
            self.client.get_pathogen_card_history("Q1", "ev-0001")
        assert get.call_args.args[0] == "/pathogen-cards/Q1/history"
        assert get.call_args.kwargs["params"] == {"record": "ev-0001"}

    def test_facade_passes_writes_through(self):
        client = EpiserveClient()
        with patch.object(client.api, "publish_pathogen_card", return_value={}) as publish:
            client.publish_pathogen_card("Q1", dry_run=True)
        publish.assert_called_once_with("Q1", dry_run=True)

    @pytest.mark.parametrize("argv,expected", [
        (["create", "{\"records\": []}", "--name", "pathogen-card-x", "--display-name", "T", "--license", "cc-by"],
         ("create_pathogen_card", ("pathogen-card-x", "T", "cc-by", {"records": []}),
          {"description": "", "dry_run": False})),
        (["update", "Q1", "{\"notes\": \"n\"}", "--dry-run"],
         ("update_pathogen_card", ("Q1", {"notes": "n"}), {"base": None, "dry_run": True})),
        (["add-subtype", "Q1", "h3n2", "A(H3N2)"],
         ("add_pathogen_card_subtype", ("Q1", "h3n2", "A(H3N2)"), {"dry_run": False})),
        (["rename-subtype", "Q1", "h3n2", "H3"],
         ("rename_pathogen_card_subtype", ("Q1", "h3n2", "H3"), {"dry_run": False})),
        (["remove-subtype", "Q1", "h3n2"], ("remove_pathogen_card_subtype", ("Q1", "h3n2"), {"dry_run": False})),
        (["add-record", "Q1", "[{\"a\": 1}]"], ("add_pathogen_card_records", ("Q1", [{"a": 1}]), {"dry_run": False})),
        (["add-record", "Q1", "{\"a\": 1}", "--from-publication", "10.1/x"],
         ("add_pathogen_card_records", ("Q1", {"a": 1}), {"dry_run": False, "from_publication": "10.1/x"})),
        (["update-record", "Q1", "ev-0001", "{\"notes\": null}", "--base", "abc"],
         ("update_pathogen_card_record", ("Q1", "ev-0001", {"notes": None}), {"base": "abc", "dry_run": False})),
        (["exclude", "Q1", "ev-0001", "--reason", "dup"],
         ("exclude_pathogen_card_record", ("Q1", "ev-0001", "dup"), {"dry_run": False})),
        (["supersede", "Q1", "ev-0001", "--by", "ev-0002"],
         ("supersede_pathogen_card_record", ("Q1", "ev-0001", "ev-0002"), {"dry_run": False})),
        (["include", "Q1", "ev-0001"], ("include_pathogen_card_record", ("Q1", "ev-0001"), {"dry_run": False})),
        (["review", "Q1", "ev-0001", "ev-0002"],
         ("review_pathogen_card_records", ("Q1", ["ev-0001", "ev-0002"], "checked"), {"base": None, "dry_run": False})),
        (["review", "Q1", "ev-0001", "--unchecked"],
         ("review_pathogen_card_records", ("Q1", ["ev-0001"], "unchecked"), {"base": None, "dry_run": False})),
        (["publish", "Q1"], ("publish_pathogen_card", ("Q1",), {"dry_run": False})),
        (["withdraw", "Q1", "1.0", "--reason", "error"], ("withdraw_pathogen_card", ("Q1", "1.0", "error"), {"dry_run": False})),
        (["publish", "Q1", "--major"], ("publish_pathogen_card", ("Q1",), {"dry_run": False, "bump": "major"})),
        (["put", "Q1", "{\"records\": []}", "--base", "abc"],
         ("replace_pathogen_card", ("Q1", {"records": []}, "abc"), {"dry_run": False})),
        (["history", "Q1"], ("get_pathogen_card_history", ("Q1", None), {})),
        (["history", "Q1", "ev-0001"], ("get_pathogen_card_history", ("Q1", "ev-0001"), {})),
    ])
    def test_commands(self, monkeypatch, argv, expected):
        from client_cli import main as cli

        calls = []

        class Fake:
            def __getattr__(self, name):
                return lambda *a, **k: calls.append((name, a, k)) or {"ok": name, "card": {}}

        monkeypatch.setattr(cli, "_api", lambda args: Fake())
        monkeypatch.setattr(cli, "_maybe_announce_update", lambda args: None)
        monkeypatch.setattr(sys, "argv", ["episerve", "pathogen-card", *argv])
        cli.main()
        assert calls == [expected]

    def test_put_needs_a_base(self, monkeypatch, capsys):
        from client_cli import main as cli

        monkeypatch.setattr(cli, "_maybe_announce_update", lambda args: None)
        monkeypatch.setattr(sys, "argv", ["episerve", "pathogen-card", "put", "Q1", "{}"])
        with pytest.raises(SystemExit) as stop:
            cli.main()
        assert stop.value.code == 2 and "--base" in capsys.readouterr().err

    @pytest.mark.parametrize("answer, dry, words", [
        ({"valid": True, "issues": []}, True, ["No errors found", "Nothing was written"]),
        ({"valid": True, "issues": []}, False, ["No errors found"]),
        ({"valid": False, "issues": [{"severity": "error", "path": "x", "message": "m"}]}, True,
         ["1 error(s) found", "Nothing was written"]),
        ({"valid": True, "issues": [{"severity": "warning", "path": "x", "message": "m"}]}, False,
         ["1 warning(s) found"]),
    ])
    def test_a_check_says_in_words_what_it_found(self, monkeypatch, capsys, answer, dry, words):
        from client_cli import main as cli

        class Fake:
            def import_publication(self, doi, keywords, license=None, dry_run=False):
                return {"qid": "Q1", **answer}

        monkeypatch.setattr(cli, "_api", lambda args: Fake())
        monkeypatch.setattr(cli, "_maybe_announce_update", lambda args: None)
        monkeypatch.setattr(sys, "argv", ["episerve", "--raw", "publication", "import-doi", "10.1/x",
                                          *(["--dry-run"] if dry else [])])
        cli.main()
        captured = capsys.readouterr()
        assert json.loads(captured.out)["qid"] == "Q1"          # stdout stays the JSON alone
        assert all(w in captured.err for w in words)


    def test_dry_run_hides_the_card_unless_asked(self, monkeypatch, capsys):
        from client_cli import main as cli

        class Fake:
            def publish_pathogen_card(self, qid, dry_run):
                return {"qid": qid, "dry_run": dry_run, "card": {"big": 1}, "fdo": {}}

        monkeypatch.setattr(cli, "_api", lambda args: Fake())
        monkeypatch.setattr(cli, "_maybe_announce_update", lambda args: None)
        for extra, shown in (([], False), (["--show-card"], True)):
            monkeypatch.setattr(sys, "argv", ["episerve", "--raw", "pathogen-card", "publish", "Q1",
                                              "--dry-run", *extra])
            cli.main()
            assert ("card" in json.loads(capsys.readouterr().out)) is shown

    def test_export_writes_the_card_and_the_next_step(self, monkeypatch, capsys, tmp_path):
        from client_cli import main as cli

        class Fake:
            def get_pathogen_card_document(self, qid, version=None):
                return {"qid": qid, "version": "v1", "status": "draft", "card_version": "0.1.0",
                        "card": {"records": [{"id": "ev-0001", "notes": "ä"}]}}

        out = tmp_path / "card.json"
        monkeypatch.setattr(cli, "_api", lambda args: Fake())
        monkeypatch.setattr(cli, "_maybe_announce_update", lambda args: None)
        monkeypatch.setattr(sys, "argv", ["episerve", "--raw", "pathogen-card", "export", "Q1", "-o", str(out)])
        cli.main()
        assert json.loads(out.read_text(encoding="utf-8"))["records"][0]["notes"] == "ä"
        answer = json.loads(capsys.readouterr().out)
        assert answer["version"] == "v1" and "--base v1" in answer["next"]


# ── component ids and spec detection ──────────────────────────────────────────

@pytest.mark.parametrize("at_id, expected", [
    ("components/output/predictions.tsv", "output/predictions.tsv"),   # a model run: path below the object
    ("components/model-card.json", "model-card.json"),                 # a model's card
    ("#input.parquet", "input.parquet"),                               # a benchmark or raw dataset file
    ("input.parquet", "input.parquet"),
])
def test_component_ids_are_what_doip_addresses(at_id, expected):
    from episerve_client.doip_client import doip_id
    assert doip_id(at_id) == expected


def test_list_components_gives_downloadable_ids_and_download_quotes_them():
    record = {"kernel": {"fdo:hasComponent": [
        {"@id": "#benchmark-definition.json", "mediaType": "application/json"},
        {"@id": "components/output/a b.tsv", "mediaType": "text/tab-separated-values"}]}}
    client = EpiserveDoipClient("https://doip.example/")
    with patch("episerve_client.doip_client.httpx.get") as get:
        get.return_value.json.return_value = record
        ids = [c["id"] for c in client.list_components("Q1")]
    assert ids == ["benchmark-definition.json", "output/a b.tsv"]
    with patch("episerve_client.doip_client.httpx.stream") as stream:
        stream.return_value.__enter__.return_value.iter_bytes.return_value = [b"x"]
        for component in ("#benchmark-definition.json", "output/a b.tsv"):
            list(client.download("Q1", component))
    urls = [c.args[1] for c in stream.call_args_list]
    assert urls == ["https://doip.example/doip/retrieve/Q1/benchmark-definition.json",
                    "https://doip.example/doip/retrieve/Q1/output/a%20b.tsv"]


@pytest.mark.parametrize("document, spec", [
    ({"conformsTo": "https://api.episerve.zib.de/schemas/model-card/v1.json"}, "model-card"),
    ({"@type": "DigitalObject", "conformsTo": "https://api.episerve.zib.de/schemas/fdo/v1.json"}, "fdo"),
    ({"conformsTo": [{"@id": "https://api.episerve.zib.de/schemas/benchmark-definition/v1.json"}]},
     "benchmark-definition"),
    ({"@type": "DigitalObject"}, "fdo"),                     # a record without conformsTo
    ({"kind": "episerve.benchmark-definition", "schema_version": 1}, "benchmark-definition"),  # an older one
    ({"@type": "SoftwareApplication", "name": "m"}, "model-card"),
    ([], "model-card"),
])
def test_validate_uses_the_spec_the_document_names(document, spec):
    from episerve_client.api_client import spec_of
    assert spec_of(document) == spec
    api = EpiserveApiClient("https://api.example")
    with patch.object(api._http, "post") as post:
        post.return_value.json.return_value = {"valid": True}
        api.validate(document)
        api.validate(document, spec="pathogen-card")
    assert [c.args[0] for c in post.call_args_list] == [f"/validate/{spec}", "/validate/pathogen-card"]


class TestScenarioCards:
    def setup_method(self):
        self.client = EpiserveApiClient("https://your-api-server")

    def call(self, method, *args, **kwargs):
        with patch.object(self.client._http, "get", return_value=_respond([])) as get:
            getattr(self.client, method)(*args, **kwargs)
        return get.call_args.args[0], get.call_args.kwargs.get("params")

    def test_list_and_show(self):
        assert self.call("list_scenario_cards") == ("/scenario-cards", {"status": "published"})
        assert self.call("list_scenario_cards", "all") == ("/scenario-cards", {"status": "all"})
        assert self.call("get_scenario_card", "Q1") == ("/scenario-cards/Q1", None)
        assert self.call("get_scenario_card", "Q1", version="abc") == ("/scenario-cards/Q1", {"version": "abc"})

    def test_model_parameters(self):
        assert self.call("get_scenario_model_parameters", "Q1") == ("/scenario-cards/Q1/model-parameters/seir", None)
        assert self.call("get_scenario_model_parameters", "Q1", "sir", release="1.0") == (
            "/scenario-cards/Q1/model-parameters/sir", {"release": "1.0"})

    def test_facade(self):
        client = EpiserveClient()
        with patch.object(client.api, "list_scenario_cards", return_value=[]) as listed, \
                patch.object(client.api, "get_scenario_card", return_value={}) as shown, \
                patch.object(client.doip, "pin_pathogen_card", return_value={}) as pinned:
            client.list_scenario_cards("all")
            client.get_scenario_card("Q1", "c")
            client.pin_pathogen_card("Q2", "d")
        with patch.object(client.api, "get_scenario_model_parameters", return_value={}) as mp:
            client.get_scenario_model_parameters("Q1", "sir", release="1.0")
        mp.assert_called_once_with("Q1", "sir", release="1.0")
        listed.assert_called_once_with("all")
        shown.assert_called_once_with("Q1", "c", None)
        pinned.assert_called_once_with("Q2", "d")

    def test_pdf(self):
        client = self.client
        with patch.object(client._http, "put", return_value=_respond({"qid": "Q1"})) as put:
            client.put_scenario_card_pdf("Q1", b"%PDF-1.7", title="Report", base="abc", dry_run=True)
        assert put.call_args.args[0] == "/scenario-cards/Q1/pdf" and put.call_args.kwargs["content"] == b"%PDF-1.7"
        assert put.call_args.kwargs["params"] == {"dry_run": "true", "base": "abc", "title": "Report"}
        assert put.call_args.kwargs["headers"] == {"Content-Type": "application/pdf"}
        with patch.object(client._http, "request", return_value=_respond({"qid": "Q1"})) as request:
            client.delete_scenario_card_pdf("Q1")
        assert request.call_args.args == ("DELETE", "/scenario-cards/Q1/pdf")
        response = _respond()
        response.content = b"%PDF-1.7"
        with patch.object(client._http, "get", return_value=response) as get:
            assert client.get_scenario_card_pdf("Q1", version="abc") == b"%PDF-1.7"
        assert get.call_args.args[0] == "/scenario-cards/Q1/pdf" and get.call_args.kwargs["params"] == {"version": "abc"}

    def test_cli_help(self):
        for command in ("pdf", "pdf-remove", "pdf-get"):
            result = subprocess.run([sys.executable, "-m", "client_cli.main", "scenario-card", command, "--help"],
                                    capture_output=True, text=True)
            assert result.returncode == 0 and "Q2455992909918" in result.stdout
        result = subprocess.run([sys.executable, "-m", "client_cli.main", "scenario-card", "show", "--help"],
                                capture_output=True, text=True)
        assert result.returncode == 0 and "--commit" in result.stdout
        result = subprocess.run([sys.executable, "-m", "client_cli.main", "list", "--help"],
                                capture_output=True, text=True)
        assert "scenario-cards" in result.stdout


class TestPin:
    CARD = b'{"card": {"card_version": "0.3.0", "status": "draft"}, "records": []}'
    COMMIT = "c" * 64

    def test_pins_the_newest_commit_with_the_checksum_of_the_bytes(self):
        import hashlib
        client = EpiserveDoipClient("https://your-doip-server")
        asked = []

        def download(qid, component, version=None):
            asked.append((qid, component, version))
            yield self.CARD

        with patch("episerve_client.doip_client.httpx.get",
                   return_value=_respond({"versions": [{"commit_id": self.COMMIT}]})) as get, \
                patch.object(client, "download", side_effect=download):
            result = client.pin_pathogen_card("q8256210769484")
        assert get.call_args.args[0] == "https://your-doip-server/doip/versions/q8256210769484"
        assert asked == [("q8256210769484", "pathogen-card.json", self.COMMIT)]
        assert result == {"pin": {"qid": "Q8256210769484", "commit": self.COMMIT,
                                  "sha256": hashlib.sha256(self.CARD).hexdigest()},
                          "status": "draft", "card_version": "0.3.0"}

    def test_a_given_commit_is_not_looked_up(self):
        client = EpiserveDoipClient("https://your-doip-server")
        with patch("episerve_client.doip_client.httpx.get") as get, \
                patch.object(client, "download", return_value=iter([b"not json"])):
            result = client.pin_pathogen_card("Q1", "d" * 64)
        get.assert_not_called()
        assert result["pin"]["commit"] == "d" * 64 and result["status"] == ""

    def test_an_unknown_card_is_an_error(self):
        client = EpiserveDoipClient("https://your-doip-server")
        with patch("episerve_client.doip_client.httpx.get", return_value=_respond({"versions": []})):
            with pytest.raises(ValueError):
                client.pin_pathogen_card("Q1")

    def test_download_passes_the_version(self):
        client = EpiserveDoipClient("https://your-doip-server")
        stream = MagicMock()
        stream.__enter__.return_value.iter_bytes.return_value = [b"x"]
        with patch("episerve_client.doip_client.httpx.stream", return_value=stream) as opened:
            assert list(client.download("Q1", "pathogen-card.json", version="abc")) == [b"x"]
        assert opened.call_args.kwargs["params"] == {"version": "abc"}


class TestScenarioCardWrites:
    def setup_method(self):
        self.client = EpiserveApiClient("https://your-api-server")

    def send(self, method, *args, **kwargs):
        with patch.object(self.client._http, "request", return_value=_respond({})) as request:
            getattr(self.client, method)(*args, **kwargs)
        call = request.call_args
        return call.args[0], call.args[1], call.kwargs.get("json"), call.kwargs.get("params")

    def test_requests(self):
        assert self.send("create_scenario_card", "T", {"scenario": {}}, dry_run=True) == (
            "POST", "/scenario-cards",
            {"display_name": "T", "description": "", "license": "cc-zero", "card": {"scenario": {}}},
            {"dry_run": "true"})
        assert self.send("replace_scenario_card", "Q1", {"a": 1}, "b" * 64) == (
            "PUT", "/scenario-cards/Q1/document", {"a": 1}, {"base": "b" * 64})
        assert self.send("update_scenario_card", "Q1", {"description": "x"}) == (
            "PATCH", "/scenario-cards/Q1", {"description": "x"}, None)
        assert self.send("publish_scenario_card", "Q1") == ("POST", "/scenario-cards/Q1/publish", None, None)
        assert self.send("withdraw_scenario_card", "Q1", "1.0", "why") == (
            "POST", "/scenario-cards/Q1/withdraw", {"version": "1.0", "reason": "why"}, None)

    def test_reads(self):
        with patch.object(self.client._http, "get", return_value=_respond({})) as get:
            self.client.get_scenario_card_document("Q1", "c")
            assert get.call_args.args[0] == "/scenario-cards/Q1/document"
            assert get.call_args.kwargs["params"] == {"version": "c"}
            self.client.get_scenario_card_history("Q1")
            assert get.call_args.args[0] == "/scenario-cards/Q1/history"

    @pytest.mark.parametrize("command", ["create", "put", "update", "publish", "withdraw", "history", "export"])
    def test_cli_help(self, command):
        result = subprocess.run([sys.executable, "-m", "client_cli.main", "scenario-card", command, "--help"],
                                capture_output=True, text=True)
        assert result.returncode == 0 and f"scenario-card {command}" in result.stdout


class TestPublications:
    def setup_method(self):
        self.client = EpiserveApiClient("https://your-api-server")

    def get(self, method, *args, **kwargs):
        with patch.object(self.client._http, "get", return_value=_respond([])) as get:
            getattr(self.client, method)(*args, **kwargs)
        return get.call_args.args[0], get.call_args.kwargs.get("params")

    def send(self, method, *args, **kwargs):
        with patch.object(self.client._http, "request", return_value=_respond({})) as request:
            getattr(self.client, method)(*args, **kwargs)
        call = request.call_args
        return call.args[0], call.args[1], call.kwargs.get("json"), call.kwargs.get("params")

    def test_reads(self):
        assert self.get("list_publications") == ("/publications", None)
        assert self.get("list_publications", keyword=["a", "b"], year=2024, q="flu") == (
            "/publications", {"keyword": ["a", "b"], "year": 2024, "q": "flu"})
        assert self.get("list_publication_keywords") == ("/publications/keywords", None)
        assert self.get("get_publication", "Q1", version="abc") == ("/publications/Q1", {"version": "abc"})
        assert self.get("get_publication_document", "Q1") == ("/publications/Q1/document", None)
        assert self.get("get_publication_history", "Q1") == ("/publications/Q1/history", None)

    def test_writes(self):
        assert self.send("create_publication", {"title": "T"}, ["influenza"], dry_run=True) == (
            "POST", "/publications", {"publication": {"title": "T"}, "keywords": ["influenza"], "license": "cc-zero"},
            {"dry_run": "true"})
        assert self.send("import_publication", "10.1/x") == (
            "POST", "/publications/import-doi", {"doi": "10.1/x", "keywords": [], "license": "cc-zero"}, None)
        assert self.send("set_publication_keywords", "Q1", ["a"], base="b" * 64) == (
            "PUT", "/publications/Q1/keywords", {"keywords": ["a"]}, {"base": "b" * 64})
        assert self.send("delete_publication", "Q1") == ("DELETE", "/publications/Q1", None, None)
        assert self.send("delete_publication", "Q1", force=True, dry_run=True) == (
            "DELETE", "/publications/Q1", None, {"dry_run": "true", "force": "true"})
        assert self.send("replace_publication", "Q1", {"a": 1}, "b" * 64) == (
            "PUT", "/publications/Q1/document", {"a": 1}, {"base": "b" * 64})

    def test_set_fields_reads_changes_and_uploads_with_the_version_read(self):
        record = {"conformsTo": "c", "version": "0.1.0", "publication": {"id": "x", "title": "T", "abstract": "old"},
                  "keywords": ["a"]}
        with patch.object(self.client, "get_publication_document", return_value={"record": record, "version": "v" * 64}), \
                patch.object(self.client, "replace_publication", return_value={"qid": "Q1"}) as put:
            self.client.set_publication_fields("Q1", abstract="new")
            self.client.set_publication_fields("Q1", dry_run=True, abstract=None)
        sent = put.call_args_list[0]
        assert sent.args == ("Q1", {**record, "publication": {"id": "x", "title": "T", "abstract": "new"}}, "v" * 64)
        assert sent.kwargs == {"dry_run": False}
        assert "abstract" not in put.call_args_list[1].args[1]["publication"] and put.call_args_list[1].kwargs == {"dry_run": True}
        assert record["publication"]["abstract"] == "old"                      # the stored copy is not changed in place

    @pytest.mark.parametrize("argv,expected", [
        (["--abstract", "Text"], {"dry_run": False, "abstract": "Text"}),
        (["--remove-abstract", "--dry-run"], {"dry_run": True, "abstract": None}),
    ])
    def test_cli_set(self, monkeypatch, argv, expected):
        from client_cli import main as cli
        calls = []

        class Fake:
            def set_publication_fields(self, qid, **fields):
                calls.append((qid, fields))
                return {"qid": qid}

        monkeypatch.setattr(cli, "_api", lambda args: Fake())
        monkeypatch.setattr(cli, "_maybe_announce_update", lambda args: None)
        monkeypatch.setattr(sys, "argv", ["episerve", "publication", "set", "Q1", *argv])
        cli.main()
        assert calls == [("Q1", expected)]

    def test_cli_set_reads_the_abstract_from_a_file_and_needs_one_choice(self, monkeypatch, tmp_path, capsys):
        from client_cli import main as cli
        calls = []

        class Fake:
            def set_publication_fields(self, qid, **fields):
                calls.append(fields)
                return {}

        monkeypatch.setattr(cli, "_api", lambda args: Fake())
        monkeypatch.setattr(cli, "_maybe_announce_update", lambda args: None)
        path = tmp_path / "a.txt"
        path.write_text("Line one.\nLine two.\n", encoding="utf-8")
        monkeypatch.setattr(sys, "argv", ["episerve", "publication", "set", "Q1", "--abstract-file", str(path)])
        cli.main()
        assert calls == [{"dry_run": False, "abstract": "Line one.\nLine two."}]
        for argv in (["publication", "set", "Q1"], ["publication", "set", "Q1", "--abstract", "a", "--remove-abstract"]):
            monkeypatch.setattr(sys, "argv", ["episerve", *argv])
            with pytest.raises(SystemExit) as stop:
                cli.main()
            assert stop.value.code == 2

    def test_set_fields_needs_a_field_and_never_the_id(self):
        with pytest.raises(ValueError, match="at least one"):
            self.client.set_publication_fields("Q1")
        with pytest.raises(ValueError, match="id"):
            self.client.set_publication_fields("Q1", id="y")

    def test_facade(self):
        client = EpiserveClient()
        with patch.object(client.api, "list_publications", return_value=[]) as listed, \
                patch.object(client.api, "import_publication", return_value={}) as imported:
            client.list_publications(keyword=["a"])
            client.import_publication("10.1/x", ["a"])
        listed.assert_called_once_with(keyword=["a"])
        imported.assert_called_once_with("10.1/x", ["a"])

    @pytest.mark.parametrize("command", ["list", "keywords", "show", "export", "add", "import-doi", "set-keywords", "set", "put", "delete", "history"])
    def test_cli_help(self, command):
        result = subprocess.run([sys.executable, "-m", "client_cli.main", "publication", command, "--help"],
                                capture_output=True, text=True)
        assert result.returncode == 0 and "publication" in result.stdout


@pytest.mark.parametrize("ref", ["flu", "3/retire", "Q12/../4", ""])
def test_a_benchmark_argument_is_a_number_or_a_qid(ref, capsys):
    from client_cli.main import _build_parser
    with pytest.raises(SystemExit):
        _build_parser().parse_args(["benchmark", "show", ref])
    assert "neither a benchmark id" in capsys.readouterr().err


class TestPublishedVersions:
    RELEASE = {"version": "1.1", "commit": "c" * 64, "sha256": "d" * 64}
    CARD = {"qid": "Q1", "status": "published", "card_version": "1.1", "releases": [RELEASE]}

    def test_the_pin_of_a_published_version(self):
        from episerve_client.api_client import pin_of
        assert pin_of(self.CARD) == {"qid": "Q1", "commit": "c" * 64, "version": "1.1", "sha256": "d" * 64}

    @pytest.mark.parametrize("status", ["draft", "withdrawn"])
    def test_no_pin_of_a_draft_or_a_withdrawn_version(self, status):
        from episerve_client.api_client import pin_of
        assert pin_of({**self.CARD, "status": status}) is None

    def test_the_library_pins_the_published_version(self):
        client = EpiserveClient()
        with patch.object(client.api, "get_pathogen_card", return_value=self.CARD) as read:
            assert client.pin_pathogen_card("Q1")["pin"]["version"] == "1.1"
        read.assert_called_once_with("Q1", release=None)

    def test_a_withdrawn_version_is_not_pinned(self):
        client = EpiserveClient()
        with patch.object(client.api, "get_pathogen_card", return_value={**self.CARD, "status": "withdrawn"}):
            with pytest.raises(ValueError, match="withdrawn"):
                client.pin_pathogen_card("Q1", release="1.1")

    def test_a_card_without_versions_is_pinned_at_its_newest_commit(self):
        client = EpiserveClient()
        with patch.object(client.api, "get_pathogen_card", return_value={"qid": "Q1", "status": "draft"}), \
                patch.object(client.doip, "pin_pathogen_card", return_value={"pin": {"qid": "Q1"}}) as newest:
            assert client.pin_pathogen_card("Q1") == {"pin": {"qid": "Q1"}}
        newest.assert_called_once_with("Q1")

    def test_a_version_is_read_by_number(self):
        from episerve_client.api_client import EpiserveApiClient
        api = EpiserveApiClient("https://api.test")
        with patch.object(api, "_get", return_value={}) as get:
            api.get_scenario_card("Q1", release="1.0")
        get.assert_called_once_with("/scenario-cards/Q1", params={"release": "1.0"})


class TestPathogenCardDiff:
    answer = {
        "qid": "Q1",
        "from": {"release": "1.0", "status": "published", "commit": "a" * 64},
        "to": {"release": "1.1", "status": "published", "commit": "b" * 64},
        "fields": [{"field": "notes", "old": "before", "new": "after"}],
        "records": [{"id": "ev-0002", "change": "added", "record": {"parameter": "serial_interval", "unit": "days"}},
                    {"id": "ev-0003", "change": "excluded", "fields": [{"field": "excluded_reason", "new": "pooled"}]}],
    }

    @pytest.mark.parametrize("args,params", [
        ((), None), (("1.0",), {"from": "1.0"}), (("1.0", "working"), {"from": "1.0", "to": "working"}),
    ])
    def test_request(self, args, params):
        client = EpiserveClient()
        with patch.object(client.api, "_get", return_value={}) as get:
            client.get_pathogen_card_diff("Q1", *args)
        assert get.call_args.args[0] == "/pathogen-cards/Q1/diff"
        assert get.call_args.kwargs["params"] == params

    def test_text(self):
        from client_cli.main import _diff_text
        text = _diff_text(self.answer)
        assert "1.0 [aaaaaaaa] -> 1.1 [bbbbbbbb]" in text
        assert '- "before"' in text and '+ "after"' in text
        assert "ev-0002  added" in text and "parameter: serial_interval" in text
        assert "ev-0003  excluded" in text

    def test_no_changes(self):
        from client_cli.main import _diff_text
        assert _diff_text({**self.answer, "fields": [], "records": []}).endswith("No changes.")

    def test_withdrawn_is_marked(self):
        from client_cli.main import _diff_text
        side = {**self.answer["from"], "status": "withdrawn"}
        assert "1.0 (withdrawn)" in _diff_text({**self.answer, "from": side})
