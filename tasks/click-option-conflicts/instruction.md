# Mutually exclusive options with `conflicts_with`

## Background

Commands often have options that cannot be combined (`--json` vs `--yaml`, `--all` vs `--id`). Today every command validates this by hand in its callback. Let an option declare the parameters it conflicts with and have Click report a usage error.

## Interface

```python
click.Option(param_decls, ..., conflicts_with: Sequence[str] | str = ())   # default: ()
click.option(*param_decls, conflicts_with=..., **attrs)
option.conflicts_with  # tuple[str, ...]
```

## Requirements

- **R1** `click.Option` and `click.option` accept `conflicts_with`: a sequence of parameter names (the Python name, e.g. `"dry_run"` for `--dry-run`) or a single string. It is stored as a tuple on `option.conflicts_with`; the default is `()`.
- **R2** A parameter counts as *provided* only if `ctx.get_parameter_source(name)` is `ParameterSource.COMMANDLINE` or `ParameterSource.ENVIRONMENT`. Values from `DEFAULT`, `DEFAULT_MAP` and `PROMPT` do not count.
- **R3** If an option and a parameter named in its `conflicts_with` are both provided, Click raises `click.UsageError` (exit code 2) with the message `"Option {a} cannot be used together with {b}."` where `a` and `b` are `param.get_error_hint(ctx)` of the declaring option and of the other parameter (e.g. `Option '--json' cannot be used together with '--yaml'.`, or `'-j' / '--json'` for an option with two flags). The command callback is not invoked.
- **R4** The check runs after all parameters are processed. Options are checked in the command's parameter declaration order, and each `conflicts_with` list in its given order; only the first conflict found is reported. If two options declare each other, exactly one error is raised, naming the earlier-declared option as `a`.
- **R5** A name in `conflicts_with` that is not the name of a parameter of the same command raises `TypeError("Unknown parameter name {name!r} in 'conflicts_with' of option {a}.")` when the command parses its arguments, even if no options were passed.
- **R6** When `ctx.resilient_parsing` is true (shell completion), no conflict check is performed.

## Examples

```python
@click.command()
@click.option("--json", "as_json", is_flag=True, conflicts_with=["yaml"])
@click.option("--yaml", is_flag=True)
@click.option("--color/--no-color", default=True)
def export(as_json, yaml, color):
    click.echo("ok")

# export --json             -> ok
# export --json --yaml      -> exit code 2
#   Error: Option '--json' cannot be used together with '--yaml'.
# YAML set via envvar + --json on the command line -> same error (ENVIRONMENT counts)
# A default value never triggers the error.
```

## Error messages

- `Option {a} cannot be used together with {b}.` (UsageError, exit code 2)
- `Unknown parameter name {name!r} in 'conflicts_with' of option {a}.` (TypeError)

## Out of scope

- Groups of options ("exactly one of"), required-together rules.
- Showing conflicts in `--help` or in `to_info_dict()`.
- Conflicts between parameters of different commands.

## Constraints

- Do not modify or delete existing tests.
- Do not add new dependencies; use only the standard library.
- Keep all behaviour not mentioned in this ticket unchanged, including `to_info_dict()` output.
