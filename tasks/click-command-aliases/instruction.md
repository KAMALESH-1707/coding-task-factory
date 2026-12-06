# Command aliases for groups

## Background

Users want short forms such as `tool ls` for `tool list`, as git and kubectl offer. Let group subcommands declare aliases that resolve to the real command, are visible in help, and cannot silently clash.

## Interface

```python
Group.add_command(cmd: Command, name: str | None = None,
                  aliases: Sequence[str] | None = None) -> None      # aliases default None
@group.command(*args, aliases: Sequence[str] = ..., **kwargs)
@group.group(*args, aliases: Sequence[str] = ..., **kwargs)
group.aliases: dict[str, str]   # alias -> canonical command name, default {}
```

## Requirements

- **R1** `Group.add_command(cmd, name=None, aliases=None)` accepts an optional sequence of alias strings. Every `Group` has an `aliases` dict (initially empty) mapping each alias to the canonical name the command was registered under.
- **R2** `Group.command(..., aliases=[...])` and `Group.group(..., aliases=[...])` register the created command with those aliases through `add_command`; `aliases` is not passed to the command class.
- **R3** `group.get_command(ctx, name)` returns the command for its canonical name or for any of its aliases. `list_commands` is unchanged and does not include aliases.
- **R4** Invoking a subcommand by alias runs that command under its canonical name: `ctx.invoked_subcommand` is the canonical name, and the subcommand's `info_name` (and therefore its usage line and `command_path`) uses the canonical name.
- **R5** In the group's `--help` "Commands" section, a command with aliases is listed as `<name> (<alias1>, <alias2>)`, aliases in registration order; commands without aliases are shown unchanged.
- **R6** `add_command` raises `ValueError("Alias {alias!r} is already in use in group {group_name!r}.")` if an alias equals an existing command name, an existing alias, the name being registered, or another alias in the same call. Nothing is registered in that case (`group.commands` and `group.aliases` are unchanged).
- **R7** `add_command` raises `ValueError("Command name {name!r} is already used as an alias in group {group_name!r}.")` when the name being registered is an existing alias. Nothing is registered.

`group_name` is the group's `name` attribute.

## Examples

```python
@click.group()
def cli(): pass

@cli.command(aliases=["ls", "l"])
def list():
    """List all items."""
    click.echo("listing")

# cli ls        -> listing   (ctx.invoked_subcommand == "list")
# cli ls --help -> "Usage: cli list [OPTIONS]"
# cli --help    -> Commands:
#                    list (ls, l)  List all items.
# cli.add_command(other, "ls")      -> ValueError: Command name 'ls' is already used as an alias in group 'cli'.
# cli.add_command(other, aliases=["list"]) -> ValueError: Alias 'list' is already in use in group 'cli'.
```

## Error messages

- `Alias {alias!r} is already in use in group {group_name!r}.` (ValueError)
- `Command name {name!r} is already used as an alias in group {group_name!r}.` (ValueError)

## Out of scope

- Aliases on the top-level `click.command`/`click.group` decorators (no parent group).
- Aliases in `CommandCollection` sources, shell completion of aliases, `to_info_dict()`.
- "Did you mean" suggestions for aliases.

## Constraints

- Do not modify or delete existing tests.
- Do not add new dependencies; use only the standard library.
- Keep all behaviour not mentioned in this ticket unchanged, including `to_info_dict()` output.
