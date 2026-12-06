# "Did you mean" suggestions for `click.Choice`

## Background

Click already suggests close matches for mistyped option names and subcommands, but not for `Choice` values: `--format jsno` only lists all choices. Add an opt-in suggestion to the invalid-choice error.

## Interface

```python
click.Choice(choices, case_sensitive: bool = True, suggest: bool = False)   # suggest default False
choice.suggest  # bool
```

## Requirements

- **R1** `click.Choice` accepts `suggest: bool = False` as a third parameter (after `case_sensitive`), stored as `choice.suggest`. With `suggest=False` every message is unchanged.
- **R2** With `suggest=True`, when a value is invalid, the invalid-choice message is the existing message followed by one space and `"Did you mean {match!r}?"`, e.g. `'jsno' is not one of 'json', 'yaml'. Did you mean 'json'?`
- **R3** The match is `difflib.get_close_matches(normalized_value, normalized_choices, n=1, cutoff=0.6)`, where both sides are produced by `normalize_choice(..., ctx)` (so with `case_sensitive=False` they are compared casefolded). The suggested text is the normalized choice string exactly as it is listed in the message.
- **R4** If no choice reaches the cutoff, the message is unchanged (no "Did you mean").
- **R5** Valid values convert exactly as before; `suggest` has no effect on successful conversion.

## Examples

```python
@click.command()
@click.option("--format", "fmt", type=click.Choice(["json", "yaml"], suggest=True))
def out(fmt): click.echo(fmt)

# out --format jsno -> exit code 2
#   Error: Invalid value for '--format': 'jsno' is not one of 'json', 'yaml'. Did you mean 'json'?
# out --format xml  -> Error: Invalid value for '--format': 'xml' is not one of 'json', 'yaml'.
# Choice(["Json", "Yaml"], case_sensitive=False, suggest=True) with "JSNO"
#   -> ... is not one of 'json', 'yaml'. Did you mean 'json'?
```

## Error messages

- Existing message + ` Did you mean {match!r}?` (only when `suggest=True` and a match exists).

## Out of scope

- Suggesting more than one value.
- Shell completion, `__repr__` and `to_info_dict()`.
- Changing the default (suggestions stay opt-in).

## Constraints

- Do not modify or delete existing tests.
- Do not add new dependencies; use only the standard library.
- Keep all behaviour not mentioned in this ticket unchanged, including `to_info_dict()` output.
