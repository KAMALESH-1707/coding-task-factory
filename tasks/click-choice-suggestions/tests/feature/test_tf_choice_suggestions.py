import enum

import pytest

import click
from click.testing import CliRunner


def invoke(choice_type, value, **ctx_settings):
    @click.command(context_settings=ctx_settings)
    @click.option("--format", "fmt", type=choice_type)
    def out(fmt):
        click.echo(repr(fmt))

    return CliRunner().invoke(out, ["--format", value])


def message(choice_type, value, ctx=None):
    with pytest.raises(click.BadParameter) as exc:
        choice_type.convert(value, None, ctx)
    return exc.value.message


def test_r1_flag_default_and_positional():
    assert click.Choice(["a"]).suggest is False
    assert click.Choice(["a"], suggest=True).suggest is True
    c = click.Choice(["a", "b"], False, True)
    assert c.case_sensitive is False and c.suggest is True


def test_r1_disabled_keeps_message():
    c = click.Choice(["json", "yaml"], suggest=False)
    assert message(c, "jsno") == "'jsno' is not one of 'json', 'yaml'."


def test_r2_appends_did_you_mean():
    c = click.Choice(["json", "yaml"], suggest=True)
    assert message(c, "jsno") == "'jsno' is not one of 'json', 'yaml'. Did you mean 'json'?"
    assert message(c, "yml") == "'yml' is not one of 'json', 'yaml'. Did you mean 'yaml'?"


def test_r2_on_command_line():
    result = invoke(click.Choice(["json", "yaml"], suggest=True), "jsno")
    assert result.exit_code == 2
    assert ("Error: Invalid value for '--format': 'jsno' is not one of 'json', 'yaml'. "
            "Did you mean 'json'?") in result.output


def test_r2_single_choice_message():
    c = click.Choice(["json"], suggest=True)
    assert message(c, "jsn") == "'jsn' is not 'json'. Did you mean 'json'?"


def test_r2_get_invalid_choice_message_directly():
    c = click.Choice(["read", "write", "execute"], suggest=True)
    assert c.get_invalid_choice_message("wirte", None) == (
        "'wirte' is not one of 'read', 'write', 'execute'. Did you mean 'write'?")


def test_r3_case_insensitive_compares_casefolded():
    c = click.Choice(["Json", "Yaml"], case_sensitive=False, suggest=True)
    assert message(c, "JSNO") == "'JSNO' is not one of 'json', 'yaml'. Did you mean 'json'?"


def test_r3_case_sensitive_uses_exact_strings():
    c = click.Choice(["Json", "Yaml"], suggest=True)
    assert message(c, "jsno") == "'jsno' is not one of 'Json', 'Yaml'."
    assert message(c, "Jsno") == "'Jsno' is not one of 'Json', 'Yaml'. Did you mean 'Json'?"


def test_r3_token_normalize_func_applied_to_input():
    result = invoke(click.Choice(["json", "yaml"], suggest=True), "JSNO",
                    token_normalize_func=lambda s: s.lower())
    assert result.exit_code == 2
    assert "Did you mean 'json'?" in result.output


def test_r3_best_match_and_enum_names():
    class Color(enum.Enum):
        RED = 1
        GREEN = 2
        BLUE = 3

    assert message(click.Choice(Color, suggest=True), "GREN") == (
        "'GREN' is not one of 'RED', 'GREEN', 'BLUE'. Did you mean 'GREEN'?")
    c = click.Choice(["apple", "maple", "staple"], suggest=True)
    assert message(c, "mapel").endswith("Did you mean 'maple'?")


def test_r3_cutoff_boundary():
    # "abcd" vs "abxy": ratio 0.5 -> below cutoff; "abcd" vs "abcx": 0.75 -> above
    assert message(click.Choice(["abxy"], suggest=True), "abcd") == "'abcd' is not 'abxy'."
    assert message(click.Choice(["abcx"], suggest=True), "abcd") == (
        "'abcd' is not 'abcx'. Did you mean 'abcx'?")


@pytest.mark.parametrize(
    ("choices", "value", "expected"),
    [
        (["abx"], "abc", "'abc' is not 'abx'. Did you mean 'abx'?"),          # ratio 0.667
        (["install", "remove"], "instal", None),                              # ratio 0.923
        (["start", "stop"], "sto", "'sto' is not one of 'start', 'stop'. Did you mean 'stop'?"),
    ],
)
def test_r3_cutoff_is_point_six(choices, value, expected):
    msg = message(click.Choice(choices, suggest=True), value)
    if expected is None:
        assert msg.endswith("Did you mean 'install'?")
    else:
        assert msg == expected


def test_r4_no_close_match_unchanged():
    c = click.Choice(["json", "yaml"], suggest=True)
    assert message(c, "xml") == "'xml' is not one of 'json', 'yaml'."
    result = invoke(c, "toml")
    assert result.exit_code == 2
    assert "Did you mean" not in result.output


def test_r5_valid_values_unaffected():
    assert click.Choice(["json", "yaml"], suggest=True).convert("json", None, None) == "json"
    c = click.Choice(["Json"], case_sensitive=False, suggest=True)
    assert c.convert("JSON", None, None) == "Json"
    result = invoke(click.Choice(["json", "yaml"], suggest=True), "yaml")
    assert result.exit_code == 0 and result.output == "'yaml'\n"
