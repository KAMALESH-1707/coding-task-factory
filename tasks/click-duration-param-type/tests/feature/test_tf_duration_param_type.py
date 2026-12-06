import datetime as dt

import pytest

import click
from click.testing import CliRunner


def conv(value, **kwargs):
    return click.Duration(**kwargs).convert(value, None, None)


def invalid_message(value):
    return f"{value!r} is not a valid duration."


def make_cli(**kwargs):
    @click.command()
    @click.option("--timeout", type=click.Duration(**kwargs), default="30s")
    def run(timeout):
        click.echo(repr(timeout.total_seconds()))

    return run


def test_r1_exported_param_type_returns_timedelta():
    assert click.Duration is click.types.Duration
    assert issubclass(click.Duration, click.ParamType)
    result = conv("90")
    assert type(result) is dt.timedelta


@pytest.mark.parametrize(
    ("text", "seconds"),
    [("90", 90), ("0", 0), ("2.5", 2.5), ("  42 ", 42), ("3600", 3600), ("0.25", 0.25)],
)
def test_r2_plain_number_means_seconds(text, seconds):
    assert conv(text) == dt.timedelta(seconds=seconds)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1h30m", dt.timedelta(hours=1, minutes=30)),
        ("1.5h", dt.timedelta(minutes=90)),
        ("1w2d", dt.timedelta(days=9)),
        ("250ms", dt.timedelta(milliseconds=250)),
        ("45s", dt.timedelta(seconds=45)),
        ("2d", dt.timedelta(days=2)),
        ("3w", dt.timedelta(weeks=3)),
        ("10m", dt.timedelta(minutes=10)),
        ("5ms", dt.timedelta(milliseconds=5)),
        ("1m5s", dt.timedelta(seconds=65)),
        ("0.5d", dt.timedelta(hours=12)),
        ("1s500ms", dt.timedelta(seconds=1.5)),
        ("1w1d1h1m1s1ms", dt.timedelta(weeks=1, days=1, hours=1, minutes=1, seconds=1, milliseconds=1)),
        ("0s", dt.timedelta(0)),
    ],
)
def test_r3_unit_components_are_summed(text, expected):
    assert conv(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [("1H30M", dt.timedelta(minutes=90)), ("2D", dt.timedelta(days=2)),
     ("5MS", dt.timedelta(milliseconds=5)), ("1W", dt.timedelta(weeks=1))],
)
def test_r3_units_are_case_insensitive(text, expected):
    assert conv(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1.5ms", dt.timedelta(microseconds=1500)),
        ("0.5w", dt.timedelta(days=3.5)),
        ("1.5s", dt.timedelta(seconds=1.5)),
        ("2.5m", dt.timedelta(seconds=150)),
        ("0.25d", dt.timedelta(hours=6)),
        ("1.5w0.5d", dt.timedelta(days=11)),
        ("45S", dt.timedelta(seconds=45)),
        ("5Ms", dt.timedelta(milliseconds=5)),
    ],
)
def test_r3_decimal_amounts_for_every_unit(text, expected):
    assert conv(text) == expected


def test_r3_outer_whitespace_ignored_inner_rejected():
    assert conv("  1h  ") == dt.timedelta(hours=1)
    with pytest.raises(click.BadParameter) as exc:
        conv("1h 30m")
    assert exc.value.message == invalid_message("1h 30m")


@pytest.mark.parametrize("text", ["30m1h", "1h1h", "1h30", "5s1m", "1ms1s", "2d1w", "1s1s", "1m1h1s"])
def test_r4_order_repeats_and_trailing_number_rejected(text):
    with pytest.raises(click.BadParameter) as exc:
        conv(text)
    assert exc.value.message == invalid_message(text)


@pytest.mark.parametrize(
    "text",
    ["", "   ", "-5", "-5s", "-1h30m", "5y", "h", "ms", "abc", "5 parsecs", "1hr", "5sec"],
)
def test_r5_invalid_text_message(text):
    with pytest.raises(click.BadParameter) as exc:
        conv(text)
    assert exc.value.message == invalid_message(text)


def test_r5_invalid_value_on_command_line():
    result = CliRunner().invoke(make_cli(), ["--timeout", "abc"])
    assert result.exit_code == 2
    assert "Error: Invalid value for '--timeout': 'abc' is not a valid duration." in result.output


def test_r6_timedelta_unchanged_and_numbers_are_seconds():
    value = dt.timedelta(minutes=2, seconds=3)
    assert conv(value) == value
    assert conv(30) == dt.timedelta(seconds=30)
    assert conv(1.5) == dt.timedelta(seconds=1.5)
    assert conv(0) == dt.timedelta(0)


def test_r6_numeric_default_converted():
    @click.command()
    @click.option("--every", type=click.Duration(), default=45)
    def cmd(every):
        click.echo(repr(every))

    result = CliRunner().invoke(cmd, [])
    assert result.exit_code == 0
    assert result.output.strip() == repr(dt.timedelta(seconds=45))


@pytest.mark.parametrize("value", [-3, -0.5, dt.timedelta(seconds=-1)])
def test_r6_negative_numbers_and_timedeltas_invalid(value):
    with pytest.raises(click.BadParameter) as exc:
        conv(value)
    assert exc.value.message == invalid_message(value)


def test_r7_bounds_are_inclusive():
    lo, hi = dt.timedelta(seconds=1), dt.timedelta(hours=2)
    assert conv("1s", min=lo, max=hi) == lo
    assert conv("1000ms", min=lo, max=hi) == lo
    assert conv("2h", min=lo, max=hi) == hi
    assert conv("120m", min=lo, max=hi) == hi


def test_r7_below_minimum_message():
    with pytest.raises(click.BadParameter) as exc:
        conv("999ms", min=dt.timedelta(seconds=1))
    assert exc.value.message == "'999ms' is shorter than the minimum duration 0:00:01."


def test_r7_above_maximum_message():
    with pytest.raises(click.BadParameter) as exc:
        conv("2h1s", max=dt.timedelta(hours=2))
    assert exc.value.message == "'2h1s' is longer than the maximum duration 2:00:00."


def test_r7_bounds_apply_to_timedelta_and_number_input():
    with pytest.raises(click.BadParameter) as exc:
        conv(dt.timedelta(days=3), max=dt.timedelta(days=1))
    assert "is longer than the maximum duration 1 day, 0:00:00." in exc.value.message
    with pytest.raises(click.BadParameter) as exc:
        conv(5, min=dt.timedelta(minutes=1))
    assert exc.value.message == "5 is shorter than the minimum duration 0:01:00."


def test_r7_bounds_on_command_line():
    cli = make_cli(min=dt.timedelta(seconds=1), max=dt.timedelta(hours=2))
    ok = CliRunner().invoke(cli, ["--timeout", "1h30m"])
    assert ok.exit_code == 0 and ok.output.strip() == "5400.0"
    high = CliRunner().invoke(cli, ["--timeout", "3h"])
    assert high.exit_code == 2
    assert "'3h' is longer than the maximum duration 2:00:00." in high.output
    low = CliRunner().invoke(cli, ["--timeout", "500ms"])
    assert low.exit_code == 2
    assert "'500ms' is shorter than the minimum duration 0:00:01." in low.output


def test_r8_name_metavar_and_repr():
    assert click.Duration.name == "duration"
    assert repr(click.Duration()) == "DURATION"
    result = CliRunner().invoke(make_cli(), ["--help"])
    assert "--timeout DURATION" in result.output
