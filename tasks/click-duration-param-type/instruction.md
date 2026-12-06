# Add a `click.Duration` parameter type

## Background

Commands often take timeouts, retry intervals and TTLs. Plain seconds are error-prone (is `3600` an hour?) and every project writes its own parser. Add a built-in parameter type that turns human time spans into `datetime.timedelta`.

## Interface

```python
import datetime
import click

class Duration(click.ParamType):           # exported as click.Duration and click.types.Duration
    name = "duration"
    def __init__(
        self,
        min: datetime.timedelta | None = None,   # inclusive lower bound, default None
        max: datetime.timedelta | None = None,   # inclusive upper bound, default None
    ) -> None: ...
```

## Requirements

- **R1** `click.Duration` is a `ParamType` exported as `click.Duration` and `click.types.Duration`; converting a valid value returns a `datetime.timedelta`.
- **R2** A string that is a plain non-negative number (integer or decimal, e.g. `"90"`, `"2.5"`) means that many seconds.
- **R3** A string made of one or more `<number><unit>` components is the sum of the components. Units: `w` (weeks), `d` (days), `h` (hours), `m` (minutes), `s` (seconds), `ms` (milliseconds). Numbers may be decimals (`"1.5h"`). Units are case-insensitive (`"1H30M"`). Leading/trailing whitespace is ignored; whitespace inside the value is not allowed (`"1h 30m"` is invalid).
- **R4** In the unit form each unit may appear at most once and units must appear in descending order `w, d, h, m, s, ms`; a bare number may not follow a unit component. `"30m1h"`, `"1h1h"` and `"1h30"` are invalid.
- **R5** Invalid input (empty or whitespace-only text, negative numbers such as `"-5"` or `"-5s"`, unknown units such as `"5y"`, a unit without a number such as `"h"`, wrong order or repeated units, any other text) fails via `self.fail` with the message `"{value!r} is not a valid duration."` where `value` is the original input, e.g. `'abc' is not a valid duration.`
- **R6** A `datetime.timedelta` value is returned unchanged; an `int` or `float` value (e.g. `default=30`) is treated as that many seconds. Negative numbers or negative timedeltas are invalid with the R5 message.
- **R7** Bounds `min` and `max` are inclusive. A result below `min` fails with `"{value!r} is shorter than the minimum duration {min}."`; above `max` fails with `"{value!r} is longer than the maximum duration {max}."`, where `min`/`max` are formatted with `str()` (e.g. `0:00:01`).
- **R8** The type's `name` is `"duration"`, so `--help` shows the metavar `DURATION`, and `repr(click.Duration())` is `'DURATION'`.

## Examples

```python
@click.command()
@click.option("--timeout", type=click.Duration(max=datetime.timedelta(hours=2)), default="30s")
def run(timeout):
    click.echo(timeout.total_seconds())

# run --timeout 1h30m        -> 5400.0
# run --timeout 1.5h         -> 5400.0
# run --timeout 250ms        -> 0.25
# run --timeout 1w2d         -> 777600.0
# run                        -> 30.0
# run --timeout 3h  -> exit code 2,
#   Error: Invalid value for '--timeout': '3h' is longer than the maximum duration 2:00:00.
# run --timeout abc -> exit code 2,
#   Error: Invalid value for '--timeout': 'abc' is not a valid duration.
```

## Error messages

| Case | Message (after `Error: Invalid value for '<param>': `) |
|---|---|
| Not parseable / negative | `'<value>' is not a valid duration.` |
| Below `min` | `'<value>' is shorter than the minimum duration <str(min)>.` |
| Above `max` | `'<value>' is longer than the maximum duration <str(max)>.` |

## Out of scope

- Months, years, ISO 8601 durations, spaces between components.
- Formatting a `timedelta` back into `1h30m` text.
- Shell completion and `to_info_dict()` changes.

## Constraints

- Do not modify or delete existing tests.
- Do not add new dependencies; use only the standard library.
- Keep all behaviour not mentioned in this ticket unchanged, including `to_info_dict()` output.
