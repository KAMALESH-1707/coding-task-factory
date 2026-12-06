# Limit invalid answers in `click.prompt` with `max_attempts`

## Background

`click.prompt` asks again forever when the input is invalid. When a script pipes wrong data into a command, it loops until stdin is exhausted, which is confusing in CI. Add an optional limit after which prompting aborts.

## Interface

```python
click.prompt(text, default=None, hide_input=False, confirmation_prompt=False,
             type=None, value_proc=None, prompt_suffix=": ", show_default=True,
             err=False, show_choices=True,
             max_attempts: int | None = None)   # new, keyword; default None = unlimited
```

## Requirements

- **R1** `click.prompt` accepts `max_attempts: int | None = None`. With the default `None`, behaviour is unchanged (it re-prompts without limit).
- **R2** A *failed attempt* is either an answer whose conversion raises a `UsageError` (its `Error: ...` message is echoed exactly as today), or a confirmation answer that does not match (`Error: The two entered values do not match.` is echoed exactly as today).
- **R3** Empty input that causes a re-prompt because there is no default is **not** a failed attempt.
- **R4** When the number of failed attempts reaches `max_attempts`, `prompt` raises `click.Abort` right after echoing that attempt's error message, without showing the prompt again. Inside a command this produces `Aborted!` and exit code 1.
- **R5** A valid (and, if `confirmation_prompt` is used, confirmed) answer given before the limit is returned normally.
- **R6** If `max_attempts` is not `None` and is less than 1, `prompt` raises `ValueError("max_attempts must be at least 1.")` before anything is prompted or echoed.

## Examples

```python
@click.command()
def setup():
    port = click.prompt("Port", type=int, max_attempts=2)
    click.echo(f"port={port}")

# input "x\n8080\n"  -> Port: x / Error: 'x' is not a valid integer. / Port: 8080 / port=8080
# input "x\ny\n"     -> two errors, then "Aborted!", exit code 1 (no third prompt)
# input "\n\nx\n9\n" with max_attempts=2 -> blank lines do not count; returns 9
```

## Error messages

- Existing conversion / mismatch messages are unchanged.
- `ValueError: max_attempts must be at least 1.`

## Out of scope

- A `max_attempts` setting on `click.option(prompt=True)` / `Option.prompt_for_value`.
- `click.confirm`.
- Changing any existing prompt text.

## Constraints

- Do not modify or delete existing tests.
- Do not add new dependencies; use only the standard library.
- Keep all behaviour not mentioned in this ticket unchanged, including `to_info_dict()` output.
