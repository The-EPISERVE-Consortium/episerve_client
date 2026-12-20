"""Tests for ``episerve run write-config``: no network, no run is started."""

import json
import subprocess
import sys
from unittest.mock import MagicMock

import httpx
import pytest

import client_cli.main as cli
from client_cli import write_config as wc

DOIP = "https://doip.test/doip/retrieve/Q1/data.parquet"
MODEL = {
    "qid": "Q9", "name": "model__x", "docker_image": "ghcr.io/test/model__x", "docker_tag": "1.2",
    "description": "A test model.",
    "parameters": {"type": "object", "required": ["prediction_length"], "properties": {
        "prediction_length": {"type": "integer", "minimum": 1, "maximum": 52},
        "history_length": {"type": "integer", "default": 10},
        "mode": {"type": "string", "enum": ["a", "b"]},
    }},
}


class FakeApi:
    def __init__(self, check=None, models=None):
        self.checked = []
        self._check = check or {"valid": True, "problems": [], "config": {}}
        self._models = [MODEL] if models is None else models

    def list_models(self):
        return self._models

    def list_datasets(self):
        return [{"qid": "Q1", "name": "Data one", "doip_url": "https://doip.test/doip/retrieve/Q1"}]

    def check_model_config(self, model, config):
        self.checked.append((model, config))
        if isinstance(self._check, Exception):
            raise self._check
        return self._check

    def trigger_model_run(self, params):  # pragma: no cover - must never be called
        raise AssertionError("write-config must not start a run")


def run(monkeypatch, argv, api=None, interactive=False):
    api = api or FakeApi()
    monkeypatch.setattr(cli, "_api", lambda args: api)
    monkeypatch.setattr(wc, "is_interactive", lambda: interactive)
    monkeypatch.setattr(sys, "argv", ["episerve", "run", "write-config", *argv])
    monkeypatch.delenv("EPISERVE_DOIP_URL", raising=False)
    return api


def read(path):
    return json.loads(path.read_text())


class TestOptions:
    def test_input_parsing_keeps_version_in_the_uri(self):
        assert wc.parse_input_option(f"input.parquet={DOIP}?version=abc1234") == ("input.parquet", DOIP + "?version=abc1234")

    @pytest.mark.parametrize("raw", ["nofilename", "=https://x/doip/retrieve/Q1/f", "a/b=lakefs://r/b/p",
                                     "x=ftp://nope", "x=https://example.org/file", "x=lakefs://repo"])
    def test_invalid_input_options(self, raw):
        with pytest.raises(wc.WriteConfigError):
            wc.parse_input_option(raw)

    def test_duplicate_file_name(self):
        with pytest.raises(wc.WriteConfigError, match="twice"):
            wc.parse_inputs([f"a={DOIP}", f"a={DOIP}"])

    def test_sql_pairs_by_name_and_second_input_only(self):
        files = wc.parse_inputs([f"a.parquet={DOIP}", f"b.parquet={DOIP}"])
        assert wc.parse_sql_options(["b.parquet=SELECT 1 FROM df"], files) == ["", "SELECT 1 FROM df"]
        assert wc.parse_sql_options(["a.parquet=SELECT 1 FROM df"], files) == ["SELECT 1 FROM df"]
        assert wc.parse_sql_options([], files) is None

    def test_sql_for_unknown_or_duplicate_input(self):
        files = wc.parse_inputs([f"a.parquet={DOIP}"])
        with pytest.raises(wc.WriteConfigError, match="matches no --input"):
            wc.parse_sql_options(["z=SELECT 1"], files)
        with pytest.raises(wc.WriteConfigError, match="two queries"):
            wc.parse_sql_options(["a.parquet=SELECT 1", "a.parquet=SELECT 2"], files)


class TestNonInteractive:
    def test_writes_a_request_that_run_start_accepts(self, monkeypatch, tmp_path):
        out = tmp_path / "params.json"
        api = run(monkeypatch, ["--model", "Q9", "--input", f"input.parquet={DOIP}", "--config",
                                '{"prediction_length": 4}', "-o", str(out)])
        cli.main()
        assert read(out) == {"model_image": "ghcr.io/test/model__x", "model_tag": "1.2",
                             "input_data_files": [[DOIP, "input.parquet"]], "config": {"prediction_length": 4}}
        assert api.checked == [("Q9", {"prediction_length": 4})]

    def test_the_request_is_accepted_by_run_start(self, monkeypatch, tmp_path):
        out = tmp_path / "params.json"
        run(monkeypatch, ["--model", "model__x", "--input", f"a.parquet={DOIP}", "--input", f"b.parquet={DOIP}",
                          "--sql", "b.parquet=SELECT * FROM df", "--config", '{"prediction_length": 4}',
                          "-o", str(out)])
        cli.main()
        seen = []

        class Start:
            def trigger_model_run(self, params):
                seen.append(params)
                return {"run_id": "x"}

        monkeypatch.setattr(cli, "_api", lambda args: Start())
        monkeypatch.setattr(sys, "argv", ["episerve", "run", "start", str(out)])
        cli.main()
        assert seen[0]["data_transformation_sql"] == ["", "SELECT * FROM df"]
        assert [f[1] for f in seen[0]["input_data_files"]] == ["a.parquet", "b.parquet"]

    def test_digest_and_tag(self, monkeypatch, tmp_path):
        out = tmp_path / "p.json"
        digest = "sha256:" + "a" * 64
        run(monkeypatch, ["--model", "Q9", "--input", f"i={DOIP}", "--config", "{}", "--model-tag", "dev",
                          "--model-digest", digest, "-o", str(out)])
        cli.main()
        assert read(out)["model_tag"] == "dev" and read(out)["model_digest"] == digest

    def test_missing_options_are_named_and_nothing_is_asked(self, monkeypatch, tmp_path, capsys):
        run(monkeypatch, ["-o", str(tmp_path / "p.json")])
        with pytest.raises(SystemExit) as exc:
            cli.main()
        assert exc.value.code == 1
        err = capsys.readouterr().err
        assert "--model" in err and "--input" in err and "--config" in err
        assert not (tmp_path / "p.json").exists()

    def test_output_is_required(self, monkeypatch, capsys):
        run(monkeypatch, ["--model", "Q9", "--input", f"i={DOIP}", "--config", "{}"])
        with pytest.raises(SystemExit):
            cli.main()
        assert "--output" in capsys.readouterr().err

    def test_existing_file_is_kept_unless_forced(self, monkeypatch, tmp_path):
        out = tmp_path / "p.json"
        out.write_text("old")
        argv = ["--model", "Q9", "--input", f"i={DOIP}", "--config", '{"prediction_length": 1}', "-o", str(out)]
        run(monkeypatch, argv)
        with pytest.raises(SystemExit):
            cli.main()
        assert out.read_text() == "old"
        run(monkeypatch, [*argv, "--force"])
        cli.main()
        assert read(out)["config"] == {"prediction_length": 1}

    def test_stdout_output_keeps_prompts_and_status_on_stderr(self, monkeypatch, capsys):
        run(monkeypatch, ["--model", "Q9", "--input", f"i={DOIP}", "--config", '{"prediction_length": 2}',
                          "-o", "-"])
        cli.main()
        out, err = capsys.readouterr()
        assert json.loads(out)["config"] == {"prediction_length": 2}
        assert "run start <file>" in err and "run start -" not in err

    def test_invalid_config_writes_nothing(self, monkeypatch, tmp_path, capsys):
        out = tmp_path / "p.json"
        run(monkeypatch, ["--model", "Q9", "--input", f"i={DOIP}", "--config", "{}", "-o", str(out)],
            api=FakeApi(check={"valid": False, "problems": ["prediction_length: required"], "config": {}}))
        with pytest.raises(SystemExit) as exc:
            cli.main()
        assert exc.value.code == 1 and not out.exists()
        assert "prediction_length: required" in capsys.readouterr().err
        assert not list(tmp_path.glob(".*tmp"))

    def test_valid_null_is_written_with_a_warning(self, monkeypatch, tmp_path, capsys):
        out = tmp_path / "p.json"
        run(monkeypatch, ["--model", "Q9", "--input", f"i={DOIP}", "--config", "{}", "-o", str(out)],
            api=FakeApi(check={"valid": None, "problems": [], "config": {}}))
        cli.main()
        assert out.exists()
        assert "NOT checked" in capsys.readouterr().err

    def test_platform_error_is_reported_and_nothing_is_written(self, monkeypatch, tmp_path, capsys):
        out = tmp_path / "p.json"
        response = httpx.Response(502, request=httpx.Request("POST", "http://x"))
        error = httpx.HTTPStatusError("bad", request=response.request, response=response)
        run(monkeypatch, ["--model", "Q9", "--input", f"i={DOIP}", "--config", "{}", "-o", str(out)],
            api=FakeApi(check=error))
        with pytest.raises(SystemExit):
            cli.main()
        assert "HTTP 502" in capsys.readouterr().err and not out.exists()

    def test_unknown_and_ambiguous_models(self, monkeypatch, tmp_path, capsys):
        for models, ref, text in (([MODEL], "nope", "no model"),
                                  ([MODEL, {**MODEL, "qid": "Q10"}], "model__x", "names 2 models")):
            run(monkeypatch, ["--model", ref, "--input", f"i={DOIP}", "--config", "{}", "-o", str(tmp_path / "p")],
                api=FakeApi(models=models))
            with pytest.raises(SystemExit):
                cli.main()
            assert text in capsys.readouterr().err

    def test_sql_without_input(self, monkeypatch, tmp_path, capsys):
        run(monkeypatch, ["--model", "Q9", "--sql", "a=SELECT 1", "--config", "{}", "-o", str(tmp_path / "p")])
        with pytest.raises(SystemExit):
            cli.main()
        assert "--sql needs --input" in capsys.readouterr().err

    def test_never_starts_a_run(self, monkeypatch, tmp_path):
        out = tmp_path / "p.json"
        api = run(monkeypatch, ["--model", "Q9", "--input", f"i={DOIP}", "--config", '{"prediction_length": 1}',
                                "-o", str(out)])
        cli.main()  # FakeApi.trigger_model_run raises if it is called
        assert api.checked


class TestFromSpec:
    SPEC = {"benchmark_id": 3, "input_data_files": [[DOIP + "?version=abc1234", "input.parquet"]],
            "data_transformation_sql": ["SELECT * FROM df"], "config": {"prediction_length": 4, "prediction_offset": 0}}

    def spec_file(self, tmp_path, spec=None):
        path = tmp_path / "spec.json"
        path.write_text(json.dumps(spec or self.SPEC))
        return str(path)

    def test_keeps_inputs_queries_and_config_and_accepts_extra_parameters(self, monkeypatch, tmp_path):
        out = tmp_path / "p.json"
        run(monkeypatch, ["--model", "Q9", "--from-spec", self.spec_file(tmp_path), "--config",
                          '{"history_length": 52, "prediction_length": 4}', "-o", str(out)])
        cli.main()
        request = read(out)
        assert request["input_data_files"] == self.SPEC["input_data_files"]
        assert request["data_transformation_sql"] == ["SELECT * FROM df"]
        assert request["config"] == {"prediction_length": 4, "prediction_offset": 0, "history_length": 52}

    def test_spec_alone_is_enough_for_the_config(self, monkeypatch, tmp_path):
        out = tmp_path / "p.json"
        run(monkeypatch, ["--model", "Q9", "--from-spec", self.spec_file(tmp_path), "--config", "{}", "-o", str(out)])
        cli.main()
        assert read(out)["config"] == self.SPEC["config"]

    @pytest.mark.parametrize("extra,text", [
        (["--input", f"x={DOIP}"], "do not combine"),
        (["--sql", "input.parquet=SELECT 1"], "do not combine"),
        (["--config", '{"prediction_length": 9}'], "the spec fixes prediction_length=4"),
    ])
    def test_conflicts_are_refused(self, monkeypatch, tmp_path, capsys, extra, text):
        run(monkeypatch, ["--model", "Q9", "--from-spec", self.spec_file(tmp_path), "-o", str(tmp_path / "p"),
                          *([] if "--config" in extra else ["--config", "{}"]), *extra])
        with pytest.raises(SystemExit):
            cli.main()
        assert text in capsys.readouterr().err

    def test_a_broken_spec_is_refused(self):
        for bad in ([], {"input_data_files": []}, {"input_data_files": [["https://x/y", "a"]]},
                    {"input_data_files": [[DOIP, "a"]], "config": []}):
            with pytest.raises(wc.WriteConfigError):
                wc.read_spec(bad)

    def test_spec_without_config_has_nothing_to_conflict_with(self):
        assert wc.merge_config({}, {"a": 1}) == {"a": 1}


class Answers:
    """A reader that returns the prepared answers in order."""

    def __init__(self, *answers):
        self.answers = list(answers)

    def __call__(self, prompt=""):
        if not self.answers:
            raise EOFError
        return self.answers.pop(0)


class TestInteractive:
    def test_prompts_for_model_inputs_and_parameters(self, monkeypatch, tmp_path):
        out = tmp_path / "p.json"
        api = run(monkeypatch, ["-o", str(out)], interactive=True)
        monkeypatch.setattr("builtins.input", Answers(
            "1",                       # model number
            DOIP,                      # input address
            "",                        # file name: default
            "SELECT * FROM df",        # query
            "n",                       # no more inputs
            "4",                       # prediction_length (required)
            "",                        # history_length: the declared default 10
            "b",                       # mode
        ))
        cli.main()
        assert read(out) == {
            "model_image": "ghcr.io/test/model__x", "model_tag": "1.2",
            "input_data_files": [[DOIP, "input.parquet"]], "data_transformation_sql": ["SELECT * FROM df"],
            "config": {"prediction_length": 4, "history_length": 10, "mode": "b"}}
        assert api.checked[0][1]["prediction_length"] == 4

    def test_required_value_is_asked_again_and_bad_type_is_rejected(self):
        answers = Answers("", "abc", "2.5", "7", "")
        config = wc.parameter_prompts({"required": ["n"], "properties": {"n": {"type": "integer"}, "m": {"type": "string"}}},
                                      reader=answers)
        assert config == {"n": 7}

    def test_an_optional_parameter_without_default_is_left_out(self):
        config = wc.parameter_prompts({"properties": {"m": {"type": "string"}}}, reader=Answers(""))
        assert config == {}

    def test_cancel_writes_nothing(self, monkeypatch, tmp_path, capsys):
        out = tmp_path / "p.json"
        run(monkeypatch, ["-o", str(out)], interactive=True)
        monkeypatch.setattr("builtins.input", Answers("1"))   # then end of input
        with pytest.raises(SystemExit) as exc:
            cli.main()
        assert exc.value.code == 1 and not out.exists()
        assert "cancelled" in capsys.readouterr().err

    def test_valid_null_asks_for_confirmation(self, monkeypatch, tmp_path):
        out = tmp_path / "p.json"
        run(monkeypatch, ["--model", "Q9", "--input", f"i={DOIP}", "--config", "{}", "-o", str(out)],
            api=FakeApi(check={"valid": None, "problems": [], "config": {}}), interactive=True)
        monkeypatch.setattr("builtins.input", Answers("n"))
        with pytest.raises(SystemExit):
            cli.main()
        assert not out.exists()


class TestDatasetSelection:
    def doip(self, commit="c0ffee", serves=True):
        doip = MagicMock()
        doip.list_components.return_value = [{"id": "data.parquet", "mediaType": "application/parquet"}]
        doip.latest_version.return_value = commit
        if serves:
            doip.download.return_value = iter([b"PAR1"])
        else:
            def broken(*a, **k):
                raise httpx.ConnectError("no")
                yield
            doip.download.side_effect = broken
        return doip

    def test_dataset_component_is_built_from_the_configured_doip_url_and_pinned(self):
        uri = wc.pick_component(FakeApi(), self.doip(), "https://doip.test/", "Q1",
                                reader=Answers("1", "y"))
        assert uri == "https://doip.test/doip/retrieve/Q1/data.parquet?version=c0ffee"

    def test_pin_is_not_claimed_when_the_commit_does_not_serve_the_file(self, capsys):
        uri = wc.pick_component(FakeApi(), self.doip(serves=False), "https://doip.test", "Q1",
                                reader=Answers("1", "y"))
        assert uri == "https://doip.test/doip/retrieve/Q1/data.parquet"
        assert "stays unpinned" in capsys.readouterr().err

    def test_declining_the_pin_says_the_input_is_unpinned(self, capsys):
        uri = wc.pick_component(FakeApi(), self.doip(), "https://doip.test", "Q1", reader=Answers("1", "n"))
        assert "?version=" not in uri
        assert "unpinned" in capsys.readouterr().err

    def test_without_a_doip_url_the_selection_fails_clearly(self):
        with pytest.raises(wc.WriteConfigError, match="EPISERVE_DOIP_URL"):
            wc.pick_component(FakeApi(), None, None, "Q1", reader=Answers())

    def test_an_explicit_input_still_works_without_a_doip_url(self, monkeypatch, tmp_path):
        out = tmp_path / "p.json"
        run(monkeypatch, ["--model", "Q9", "--input", f"i={DOIP}", "--config", '{"prediction_length": 1}',
                          "-o", str(out)])
        cli.main()
        assert out.exists()

    def test_a_non_production_doip_url_is_used(self):
        uri = wc.pick_component(FakeApi(), self.doip(), "http://localhost:3568", "Q1", reader=Answers("1", "n"))
        assert uri.startswith("http://localhost:3568/doip/retrieve/Q1/")

    def test_no_files_and_bad_choice(self):
        doip = self.doip()
        doip.list_components.return_value = []
        with pytest.raises(wc.WriteConfigError, match="no files"):
            wc.pick_component(FakeApi(), doip, "https://d", "Q1", reader=Answers())
        with pytest.raises(wc.WriteConfigError, match="no file chosen"):
            wc.pick_component(FakeApi(), self.doip(), "https://d", "Q1", reader=Answers("9"))


class TestHelp:
    def test_run_help_lists_the_subcommands_and_the_new_command_says_nothing_is_started(self):
        parser = cli._build_parser()
        commands = dict(_all(parser))
        assert "write-config" in commands[("run",)].format_help()
        text = commands[("run", "write-config")].format_help()
        assert "Nothing is started" in text and "run start params.json" in text
        assert "requires a token" not in text


def _all(parser, path=()):
    import argparse

    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, sub in action.choices.items():
                yield (*path, name), sub
                yield from _all(sub, (*path, name))


class TestReviewFindings:
    @pytest.mark.parametrize("name", ["config.json", "Config.JSON", "..", ".", "a\\b"])
    def test_reserved_and_unsafe_file_names_are_refused(self, name):
        with pytest.raises(wc.WriteConfigError):
            wc.parse_input_option(f"{name}={DOIP}")

    def test_reserved_name_is_refused_in_a_spec_and_when_prompted(self, capsys):
        with pytest.raises(wc.WriteConfigError, match="reserved"):
            wc.read_spec({"input_data_files": [[DOIP, "config.json"]], "config": {}})
        answers = Answers(DOIP, "config.json", DOIP, "input.parquet", "", "n")
        files, sql = wc.prompt_inputs(FakeApi(), None, None, reader=answers)
        assert files == [[DOIP, "input.parquet"]] and sql is None
        assert "reserved" in capsys.readouterr().err

    def test_option_path_refuses_the_reserved_name(self, monkeypatch, tmp_path, capsys):
        run(monkeypatch, ["--model", "Q9", "--input", f"config.json={DOIP}", "--config", "{}",
                          "-o", str(tmp_path / "p.json")])
        with pytest.raises(SystemExit):
            cli.main()
        assert "reserved" in capsys.readouterr().err and not (tmp_path / "p.json").exists()

    def test_an_address_on_a_host_the_platform_does_not_list_is_refused(self):
        files = [["https://other.example/doip/retrieve/Q1/f.parquet", "input.parquet"]]
        with pytest.raises(wc.WriteConfigError, match="ignores the host"):
            wc.check_hosts(files, {"doip.test"})
        assert wc.check_hosts([["https://doip.test/doip/retrieve/Q1/f.parquet", "i"]], {"doip.test"})
        assert wc.check_hosts([["lakefs://r/b/p", "i"]], {"doip.test"}) == []

    def test_platform_hosts_come_from_the_records_not_from_doip_url_setting(self, monkeypatch, tmp_path, capsys):
        assert wc.platform_doip_hosts([{"doip_url": "https://doip.test/doip/retrieve/Q1"}], [{}, {"doip_url": ""}]) \
            == {"doip.test"}
        monkeypatch.setattr(FakeApi, "list_datasets",
                            lambda self: [{"qid": "Q1", "doip_url": "https://doip.test/doip/retrieve/Q1"}])
        argv = ["--model", "Q9", "--config", '{"prediction_length": 1}']
        # pointing --doip-url at the foreign host does not make its addresses acceptable
        run(monkeypatch, [*argv, "--doip-url", "https://other.example",
                          "--input", "i=https://other.example/doip/retrieve/Q1/f", "-o", str(tmp_path / "a")])
        with pytest.raises(SystemExit):
            cli.main()
        assert "ignores the host" in capsys.readouterr().err and not (tmp_path / "a").exists()
        run(monkeypatch, [*argv, "--input", "i=https://doip.test/doip/retrieve/Q1/f", "-o", str(tmp_path / "b")])
        cli.main()
        assert "not used" in capsys.readouterr().err

    def test_without_a_listed_host_the_request_is_refused_unless_acknowledged(self):
        files = [["https://doip.test/doip/retrieve/Q1/f", "i"]]
        with pytest.raises(wc.WriteConfigError, match="--allow-unverified-host"):
            wc.check_hosts(files, set())
        notes = wc.check_hosts(files, set(), allow_unverified=True)
        assert any("NOT checked" in n for n in notes)
        assert wc.check_hosts([["lakefs://r/b/p", "i"]], set()) == []

    def test_cli_refuses_when_the_platform_lists_no_host(self, monkeypatch, tmp_path, capsys):
        monkeypatch.setattr(FakeApi, "list_datasets", lambda self: [])
        argv = ["--model", "Q9", "--config", '{"prediction_length": 1}', "--input", f"i={DOIP}"]
        run(monkeypatch, [*argv, "-o", str(tmp_path / "a")])
        with pytest.raises(SystemExit):
            cli.main()
        assert "--allow-unverified-host" in capsys.readouterr().err and not (tmp_path / "a").exists()
        run(monkeypatch, [*argv, "--allow-unverified-host", "-o", str(tmp_path / "b")])
        cli.main()
        assert (tmp_path / "b").exists()

    @pytest.mark.parametrize("path", ["my%20file.parquet", "my file.parquet", "a#b.parquet"])
    def test_addresses_the_runner_would_read_under_another_name_are_refused(self, path):
        with pytest.raises(wc.WriteConfigError):
            wc.parse_input_option(f"i=https://doip.test/doip/retrieve/Q1/{path}")
        wc.parse_input_option("i=https://doip.test/doip/retrieve/Q1/sub/a-b_c.1.parquet?version=abc1234")

    @pytest.mark.parametrize("uri", [
        "https://doip.test/doip/retrieve/Q1",                     # no component
        "https://doip.test/doip/retrieve/Q1/",                    # empty component
        "https://doip.test/doip/retrieve/Q1/a//b.parquet",        # empty path part
        "https://doip.test/doip/retrieve/Q1/../b.parquet",        # relative part
        "https://doip.test/doip/retrieve/notaqid/f.parquet",      # not a QID
        "https://doip.test/doip/retrieve/q1792274309877/f.parquet",  # lowercase q: the runner keeps it as written
        "https://doip.test/doip/retrieve/Q1/f.parquet?foo=bar",   # unsupported query
        "https://doip.test/doip/retrieve/Q1/f.parquet?version=",  # empty version
        "https://doip.test/doip/retrieve/Q1/f.parquet?version=ABCDEF1",  # commit ids are lowercase
        "lakefs://repo/main/f.parquet?version=ABCDEF1234",
        "https://doip.test/doip/retrieve/Q1/f.parquet?version=zz1&x=1",
        "https:///doip/retrieve/Q1/f.parquet",                    # no host
        "https://doip.test/xdoip/retrieve/Q1/f.parquet",          # not the /doip/retrieve/ boundary
        "https://doip.test/doip/retrievex/Q1/f.parquet",
        "https://doip.test/doip/retrieve/Q1/f.parquet/doip/retrieve/",  # nothing after the last boundary
        "lakefs://repo//file.parquet",                            # no branch
        "lakefs://repo/main/",                                    # no path
        "lakefs://repo/main",                                     # no path at all
        "lakefs:///main/f.parquet",                               # no repository
        "lakefs://repo/main/a//b",                                # empty part
        "lakefs://repo/main/f.parquet?foo=bar",                   # unsupported query
    ])
    def test_malformed_input_addresses_are_refused(self, uri):
        with pytest.raises(wc.WriteConfigError):
            wc.check_uri(uri)

    @pytest.mark.parametrize("uri", [
        "https://doip.test/doip/retrieve/Q1792274309877/input.parquet",
        "https://doip.test/doip/retrieve/Q1/sub/dir/f.parquet?version=" + "a" * 64,
        "http://localhost:3568/doip/retrieve/Q1/f.parquet",
        "https://doip.test/gateway/doip/retrieve/Q1/f.parquet",
        "lakefs://data-processed/main/00/00/01/Q1/components/f.parquet",
        "lakefs://data-processed/main/x/f.parquet?version=abcdef1",
    ])
    def test_well_formed_input_addresses_are_accepted(self, uri):
        wc.check_uri(uri)

    def test_a_component_name_that_needs_encoding_is_refused_in_the_wizard(self):
        doip = MagicMock()
        doip.list_components.return_value = [{"id": "my file.parquet", "mediaType": ""}]
        with pytest.raises(wc.WriteConfigError, match="needs URL encoding"):
            wc.pick_component(FakeApi(), doip, "https://doip.test", "Q1", reader=Answers("1", "n"))
        doip.list_components.return_value = [{"id": "50%.parquet", "mediaType": ""}]
        with pytest.raises(wc.WriteConfigError, match="needs URL encoding"):
            wc.pick_component(FakeApi(), doip, "https://doip.test", "Q1", reader=Answers("1", "n"))

    def test_from_spec_needs_no_config_when_the_spec_has_one(self, monkeypatch, tmp_path):
        spec = tmp_path / "spec.json"
        spec.write_text(json.dumps({"input_data_files": [[DOIP, "input.parquet"]],
                                    "config": {"prediction_length": 4}}))
        out = tmp_path / "p.json"
        api = run(monkeypatch, ["--model", "Q9", "--from-spec", str(spec), "-o", str(out)])
        cli.main()
        assert read(out)["config"] == {"prediction_length": 4}
        assert api.checked == [("Q9", {"prediction_length": 4})]

    def test_an_empty_spec_config_goes_to_the_model_validator(self, monkeypatch, tmp_path, capsys):
        spec = tmp_path / "spec.json"
        spec.write_text(json.dumps({"input_data_files": [[DOIP, "input.parquet"]], "config": {}}))
        out = tmp_path / "p.json"
        api = run(monkeypatch, ["--model", "Q9", "--from-spec", str(spec), "-o", str(out)])
        cli.main()   # a model without required parameters accepts {}
        assert api.checked == [("Q9", {})] and read(out)["config"] == {}
        out.unlink()
        run(monkeypatch, ["--model", "Q9", "--from-spec", str(spec), "-o", str(out)],
            api=FakeApi(check={"valid": False, "problems": ["prediction_length: required"], "config": {}}))
        with pytest.raises(SystemExit):
            cli.main()
        assert "prediction_length: required" in capsys.readouterr().err and not out.exists()

    def test_valid_null_does_not_claim_the_config_was_checked(self, monkeypatch, tmp_path, capsys):
        run(monkeypatch, ["--model", "Q9", "--input", f"i={DOIP}", "--config", "{}", "-o", str(tmp_path / "p.json")],
            api=FakeApi(check={"valid": None, "problems": [], "config": {}}))
        cli.main()
        err = capsys.readouterr().err
        assert "NOT checked" in err and "Checked: the config" not in err
        assert "Not checked: the config" in err

    def test_a_checked_config_says_so(self, monkeypatch, tmp_path, capsys):
        run(monkeypatch, ["--model", "Q9", "--input", f"i={DOIP}", "--config", '{"prediction_length": 1}',
                          "-o", str(tmp_path / "p.json")])
        cli.main()
        assert "Checked: the config against the model card" in capsys.readouterr().err


class TestLastFindings:
    def test_digest_is_validated_before_saving(self, monkeypatch, tmp_path, capsys):
        for bad in ("invalid", "sha256:" + "A" * 64, "sha256:" + "a" * 63):
            out = tmp_path / "p.json"
            run(monkeypatch, ["--model", "Q9", "--input", f"i={DOIP}", "--config", "{}", "--model-digest", bad,
                              "-o", str(out)])
            with pytest.raises(SystemExit) as exc:
                cli.main()
            assert exc.value.code == 1 and not out.exists()
            assert "sha256:" in capsys.readouterr().err
        good = "sha256:" + "a" * 64
        run(monkeypatch, ["--model", "Q9", "--input", f"i={DOIP}", "--config", '{"prediction_length": 1}',
                          "--model-digest", good, "-o", str(tmp_path / "ok.json")])
        cli.main()
        assert read(tmp_path / "ok.json")["model_digest"] == good

    def test_a_spec_with_two_inputs_of_the_same_name_is_refused(self):
        with pytest.raises(wc.WriteConfigError, match="overwrite"):
            wc.read_spec({"input_data_files": [[DOIP, "a.parquet"], [DOIP + "?version=abc1234", "a.parquet"]]})
        wc.read_spec({"input_data_files": [[DOIP, "a.parquet"], [DOIP, "b.parquet"]]})

    def test_malformed_json_in_an_existing_file_is_a_short_error(self, tmp_path, capsys):
        bad = tmp_path / "bad.json"
        bad.write_text("{not json")
        with pytest.raises(SystemExit) as exc:
            cli._load_json(str(bad))
        assert exc.value.code == 1
        err = capsys.readouterr().err
        assert "not valid JSON" in err and "Traceback" not in err
        binary = tmp_path / "bin.json"
        binary.write_bytes(b"\xff\xfe\x00")
        with pytest.raises(SystemExit):
            cli._load_json(str(binary))

    def test_the_cli_reports_a_broken_config_file_without_a_traceback(self, tmp_path):
        bad = tmp_path / "c.json"
        bad.write_text("{oops")
        result = subprocess.run([sys.executable, "-m", "client_cli.main", "run", "start", str(bad)],
                                capture_output=True, text=True)
        assert result.returncode == 1 and "Traceback" not in result.stderr and "not valid JSON" in result.stderr
