import pytest

import click
from click.testing import CliRunner


def make(**kwargs):
    @click.command()
    def setup():
        port = click.prompt("Port", type=int, **kwargs)
        click.echo(f"port={port}")

    return setup


def run(input_text, **kwargs):
    return CliRunner().invoke(make(**kwargs), input=input_text)


def test_r1_none_means_unlimited():
    result = run("a\nb\nc\nd\ne\n7\n", max_attempts=None)
    assert result.exit_code == 0
    assert result.output.count("Error: ") == 5
    assert result.output.endswith("port=7\n")


def test_r2_conversion_error_message_unchanged_and_counted():
    result = run("x\n8080\n", max_attempts=2)
    assert result.exit_code == 0
    assert result.output == "Port: x\nError: 'x' is not a valid integer.\nPort: 8080\nport=8080\n"


def test_r2_confirmation_mismatch_counts():
    result = run("1\n2\n3\n4\n5\n5\n", max_attempts=2, confirmation_prompt=True)
    assert result.exit_code == 1
    assert result.output.count("Error: The two entered values do not match.") == 2
    assert result.output.endswith("Aborted!\n")
    assert "port=" not in result.output


def test_r2_conversion_and_mismatch_share_one_counter():
    result = run("x\n1\n2\n3\n3\n", max_attempts=2, confirmation_prompt=True)
    assert result.exit_code == 1
    assert "Error: 'x' is not a valid integer." in result.output
    assert "Error: The two entered values do not match." in result.output
    assert result.output.endswith("Aborted!\n")


def test_r3_blank_lines_do_not_count():
    result = run("\n\n\nx\n9\n", max_attempts=2)
    assert result.exit_code == 0
    assert result.output.endswith("port=9\n")
    result = run("\n\n5\n", max_attempts=1)
    assert result.exit_code == 0
    assert result.output.endswith("port=5\n")


def test_r4_aborts_after_limit_without_new_prompt():
    result = run("x\ny\nz\n", max_attempts=2)
    assert result.exit_code == 1
    assert result.output == (
        "Port: x\nError: 'x' is not a valid integer.\n"
        "Port: y\nError: 'y' is not a valid integer.\nAborted!\n")


def test_r4_limit_of_one():
    result = run("x\n5\n", max_attempts=1)
    assert result.exit_code == 1
    assert result.output == "Port: x\nError: 'x' is not a valid integer.\nAborted!\n"


@pytest.mark.parametrize("limit", [1, 3, 5])
def test_r4_exact_number_of_failures(limit):
    result = run("bad\n" * (limit + 3), max_attempts=limit)
    assert result.exit_code == 1
    assert result.output.count("Error: 'bad' is not a valid integer.") == limit
    assert result.output.count("Port:") == limit


def test_r4_raises_abort_exception():
    seen = []

    @click.command()
    def cmd():
        try:
            click.prompt("N", type=int, max_attempts=1)
        except click.Abort:
            seen.append("abort")

    result = CliRunner().invoke(cmd, input="q\n")
    assert result.exit_code == 0
    assert seen == ["abort"]


def test_r5_valid_answer_before_limit_returned():
    result = run("x\ny\n42\n", max_attempts=3)
    assert result.exit_code == 0
    assert result.output.endswith("port=42\n")
    result = run("1\n2\n5\n5\n", max_attempts=2, confirmation_prompt=True)
    assert result.exit_code == 0
    assert result.output.endswith("port=5\n")


def test_r5_default_value_still_used():
    @click.command()
    def cmd():
        click.echo(click.prompt("Port", type=int, default=80, max_attempts=1))

    result = CliRunner().invoke(cmd, input="\n")
    assert result.exit_code == 0
    assert result.output.endswith("80\n")


@pytest.mark.parametrize("bad", [0, -1, -10])
def test_r6_invalid_limit_raises_before_prompting(bad):
    result = run("5\n", max_attempts=bad)
    assert isinstance(result.exception, ValueError)
    assert str(result.exception) == "max_attempts must be at least 1."
    assert result.output == ""
