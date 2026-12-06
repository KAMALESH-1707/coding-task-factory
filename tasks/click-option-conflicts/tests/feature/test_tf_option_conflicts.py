import pytest

import click
from click.core import ParameterSource
from click.testing import CliRunner


def make_export(calls):
    @click.command()
    @click.option("--json", "as_json", is_flag=True, conflicts_with=["yaml"])
    @click.option("--yaml", is_flag=True, envvar="TF_EXPORT_YAML")
    @click.option("--color/--no-color", default=True)
    @click.option("--level", default="info", conflicts_with="color")
    def export(as_json, yaml, color, level):
        calls.append((as_json, yaml, color, level))
        click.echo("ok")

    return export


def test_r1_attribute_defaults_and_normalisation():
    assert click.Option(["--a"]).conflicts_with == ()
    assert click.Option(["--a"], conflicts_with=["b", "c"]).conflicts_with == ("b", "c")
    assert click.Option(["--a"], conflicts_with="b").conflicts_with == ("b",)
    cmd = make_export([])
    by_name = {p.name: p for p in cmd.params}
    assert by_name["as_json"].conflicts_with == ("yaml",)
    assert by_name["level"].conflicts_with == ("color",)
    assert isinstance(by_name["as_json"].conflicts_with, tuple)


def test_r2_default_values_do_not_count():
    calls = []

    @click.command()
    @click.option("--json", "as_json", is_flag=True, conflicts_with=["yaml"])
    @click.option("--yaml", is_flag=True, default=True)
    def cmd(as_json, yaml):
        calls.append(yaml)

    result = CliRunner().invoke(cmd, ["--json"])
    assert result.exit_code == 0, result.output
    assert calls == [True]


def test_r2_default_map_does_not_count():
    calls = []

    @click.command(context_settings={"default_map": {"yaml": True}})
    @click.option("--json", "as_json", is_flag=True, conflicts_with=["yaml"])
    @click.option("--yaml", is_flag=True)
    def cmd(as_json, yaml):
        calls.append((as_json, yaml))

    result = CliRunner().invoke(cmd, ["--json"])
    assert result.exit_code == 0, result.output
    assert calls == [(True, True)]


def test_r2_prompted_value_does_not_count():
    calls = []

    @click.command()
    @click.option("--tag", conflicts_with=["name"])
    @click.option("--name", prompt=True)
    @click.pass_context
    def cmd(ctx, tag, name):
        calls.append(ctx.get_parameter_source("name"))

    result = CliRunner().invoke(cmd, ["--tag", "t"], input="bob\n")
    assert result.exit_code == 0, result.output
    assert calls == [ParameterSource.PROMPT]


def test_r2_environment_counts_as_provided():
    calls = []
    result = CliRunner().invoke(make_export(calls), ["--json"], env={"TF_EXPORT_YAML": "1"})
    assert result.exit_code == 2
    assert "Error: Option '--json' cannot be used together with '--yaml'." in result.output
    assert calls == []


def test_r2_declaring_option_from_environment_counts():
    calls = []

    @click.command()
    @click.option("--json", "as_json", is_flag=True, envvar="TF_JSON", conflicts_with=["yaml"])
    @click.option("--yaml", is_flag=True, envvar="TF_YAML")
    def cmd(as_json, yaml):
        calls.append((as_json, yaml))

    runner = CliRunner()
    for args, env in ((["--yaml"], {"TF_JSON": "1"}), ([], {"TF_JSON": "1", "TF_YAML": "1"})):
        result = runner.invoke(cmd, args, env=env)
        assert result.exit_code == 2, (args, env, result.output)
        assert "Error: Option '--json' cannot be used together with '--yaml'." in result.output
    assert runner.invoke(cmd, [], env={"TF_JSON": "1"}).exit_code == 0
    assert calls == [(True, False)]


def test_r2_single_option_is_fine():
    calls = []
    runner = CliRunner()
    assert runner.invoke(make_export(calls), ["--json"]).exit_code == 0
    assert runner.invoke(make_export(calls), ["--yaml"]).exit_code == 0
    assert runner.invoke(make_export(calls), ["--level", "debug"]).exit_code == 0
    assert len(calls) == 3


def test_r3_usage_error_message_and_no_callback():
    calls = []
    result = CliRunner().invoke(make_export(calls), ["--json", "--yaml"])
    assert result.exit_code == 2
    assert "Error: Option '--json' cannot be used together with '--yaml'." in result.output
    assert calls == []


def test_r3_non_flag_option_and_secondary_flag():
    calls = []
    result = CliRunner().invoke(make_export(calls), ["--level", "debug", "--no-color"])
    assert result.exit_code == 2
    assert "Error: Option '--level' cannot be used together with '--color'." in result.output
    assert calls == []


def test_r3_hint_lists_all_flags():
    @click.command()
    @click.option("-j", "--json", "as_json", is_flag=True, conflicts_with=["yaml"])
    @click.option("-y", "--yaml", is_flag=True)
    def cmd(as_json, yaml):
        pass

    result = CliRunner().invoke(cmd, ["-j", "-y"])
    assert result.exit_code == 2
    assert ("Error: Option '-j' / '--json' cannot be used together with '-y' / '--yaml'."
            in result.output)


def test_r3_raises_usage_error_from_make_context():
    cmd = make_export([])
    with pytest.raises(click.UsageError) as exc:
        cmd.make_context("export", ["--yaml", "--json"])
    assert exc.value.message == "Option '--json' cannot be used together with '--yaml'."
    assert exc.value.exit_code == 2


def test_r3_conflict_with_argument():
    @click.command()
    @click.option("--all", "all_", is_flag=True, conflicts_with=["name"])
    @click.argument("name", required=False)
    def cmd(all_, name):
        click.echo("ran")

    assert CliRunner().invoke(cmd, ["--all"]).exit_code == 0
    result = CliRunner().invoke(cmd, ["--all", "bob"])
    assert result.exit_code == 2
    assert "Error: Option '--all' cannot be used together with '[NAME]'." in result.output
    assert "ran" not in result.output


def test_r4_mutual_declaration_reports_once_earlier_first():
    @click.command()
    @click.option("--json", "as_json", is_flag=True, conflicts_with=["yaml"])
    @click.option("--yaml", is_flag=True, conflicts_with=["as_json"])
    def cmd(as_json, yaml):
        pass

    result = CliRunner().invoke(cmd, ["--yaml", "--json"])
    assert result.exit_code == 2
    assert result.output.count("cannot be used together") == 1
    assert "Error: Option '--json' cannot be used together with '--yaml'." in result.output


def test_r4_first_conflict_in_declaration_and_list_order():
    @click.command()
    @click.option("--b", is_flag=True)
    @click.option("--a", is_flag=True, conflicts_with=["c", "b"])
    @click.option("--c", is_flag=True, conflicts_with=["b"])
    def cmd(a, b, c):
        pass

    result = CliRunner().invoke(cmd, ["--c", "--b", "--a"])
    assert result.exit_code == 2
    assert result.output.count("cannot be used together") == 1
    assert "Error: Option '--a' cannot be used together with '--c'." in result.output


def test_r4_check_runs_after_all_parameters_processed():
    @click.command()
    @click.option("--a", type=int, conflicts_with=["b"])
    @click.option("--b", type=int)
    def cmd(a, b):
        pass

    # a later invalid value is reported by normal processing first
    result = CliRunner().invoke(cmd, ["--a", "1", "--b", "x"])
    assert result.exit_code == 2
    assert "'x' is not a valid integer" in result.output


def test_r5_unknown_name_raises_type_error_even_without_args():
    @click.command()
    @click.option("--json", "as_json", is_flag=True, conflicts_with=["yml"])
    def cmd(as_json):
        click.echo("ran")

    for args in ([], ["--json"]):
        result = CliRunner().invoke(cmd, args)
        assert isinstance(result.exception, TypeError)
        assert str(result.exception) == (
            "Unknown parameter name 'yml' in 'conflicts_with' of option '--json'.")
        assert "ran" not in result.output


def test_r6_resilient_parsing_skips_check():
    cmd = make_export([])
    ctx = cmd.make_context("export", ["--json", "--yaml"], resilient_parsing=True)
    assert ctx.params["as_json"] is True
    assert ctx.params["yaml"] is True

    @click.command()
    @click.option("--json", "as_json", is_flag=True, conflicts_with=["missing"])
    def bad(as_json):
        pass

    ctx = bad.make_context("bad", ["--json"], resilient_parsing=True)
    assert ctx.params["as_json"] is True
