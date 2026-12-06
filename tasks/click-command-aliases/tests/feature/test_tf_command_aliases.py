import re

import pytest

import click
from click.testing import CliRunner


def build():
    @click.group()
    def cli():
        pass

    @cli.command(aliases=["ls", "l"])
    @click.pass_context
    def list(ctx):
        """List all items."""
        click.echo(f"list:{ctx.parent.invoked_subcommand}:{ctx.info_name}:{ctx.command_path}")

    @cli.command()
    def remove():
        """Remove an item."""
        click.echo("removed")

    @cli.group(aliases=["cfg"])
    def config():
        """Manage configuration."""

    @config.command(aliases=["g"])
    def get():
        click.echo("got")

    return cli


def test_r1_add_command_records_aliases():
    grp = click.Group("tool")
    assert grp.aliases == {}
    grp.add_command(click.Command("list"), aliases=["ls", "l"])
    grp.add_command(click.Command("x"), "show", aliases=["s"])
    assert grp.aliases == {"ls": "list", "l": "list", "s": "show"}
    assert set(grp.commands) == {"list", "show"}


def test_r1_each_group_has_own_alias_dict():
    a, b = click.Group("a"), click.Group("b")
    a.add_command(click.Command("x"), aliases=["y"])
    assert b.aliases == {}


def test_r2_decorators_forward_aliases():
    cli = build()
    assert cli.aliases == {"ls": "list", "l": "list", "cfg": "config"}
    assert cli.commands["config"].aliases == {"g": "get"}
    assert isinstance(cli.commands["config"], click.Group)


def test_r3_get_command_resolves_aliases_list_commands_unchanged():
    cli = build()
    ctx = click.Context(cli)
    assert cli.get_command(ctx, "ls") is cli.commands["list"]
    assert cli.get_command(ctx, "l") is cli.commands["list"]
    assert cli.get_command(ctx, "cfg") is cli.commands["config"]
    assert cli.get_command(ctx, "list") is cli.commands["list"]
    assert cli.get_command(ctx, "nope") is None
    assert cli.list_commands(ctx) == ["config", "list", "remove"]


@pytest.mark.parametrize("name", ["ls", "l", "list"])
def test_r4_alias_runs_command_under_canonical_name(name):
    result = CliRunner().invoke(build(), [name])
    assert result.exit_code == 0, result.output
    assert result.output == "list:list:list:cli list\n"


def test_r4_usage_line_uses_canonical_name():
    result = CliRunner().invoke(build(), ["ls", "--help"])
    assert result.exit_code == 0
    assert result.output.startswith("Usage: cli list [OPTIONS]")


def test_r4_nested_group_alias():
    result = CliRunner().invoke(build(), ["cfg", "g"])
    assert result.exit_code == 0
    assert result.output == "got\n"


def test_r4_unknown_name_still_errors():
    result = CliRunner().invoke(build(), ["lss"])
    assert result.exit_code == 2
    assert "No such command 'lss'" in result.output


def test_r5_help_lists_aliases_in_registration_order():
    result = CliRunner().invoke(build(), ["--help"])
    lines = result.output.splitlines()
    assert any(re.fullmatch(r"\s+list \(ls, l\)\s+List all items\.", ln) for ln in lines)
    assert any(re.fullmatch(r"\s+config \(cfg\)\s+Manage configuration\.", ln) for ln in lines)
    assert any(re.fullmatch(r"\s+remove\s+Remove an item\.", ln) for ln in lines)


def test_r5_alias_order_is_registration_order():
    grp = click.Group("tool")
    grp.add_command(click.Command("sync", help="Sync."), aliases=["zz", "aa", "mm"])
    out = CliRunner().invoke(grp, ["--help"]).output
    assert "sync (zz, aa, mm)" in out


def test_r5_help_uses_registration_name_with_aliases():
    grp = click.Group("tool")
    grp.add_command(click.Command("x", help="Show things."), "show", aliases=["s"])
    out = CliRunner().invoke(grp, ["--help"]).output
    assert any(re.fullmatch(r"\s+show \(s\)\s+Show things\.", ln) for ln in out.splitlines()), out
    assert CliRunner().invoke(grp, ["s"]).exit_code == 0


def _snapshot(grp):
    return dict(grp.commands), dict(grp.aliases)


@pytest.mark.parametrize(
    ("kwargs", "alias"),
    [
        ({"aliases": ["list"]}, "list"),        # existing command name
        ({"aliases": ["ls"]}, "ls"),            # existing alias
        ({"aliases": ["other"]}, "other"),      # its own name
        ({"aliases": ["x", "x"]}, "x"),         # duplicate in the same call
        ({"aliases": ["ok", "ls"]}, "ls"),      # partial: nothing may be registered
    ],
)
def test_r6_alias_collisions_rejected_atomically(kwargs, alias):
    cli = build()
    before = _snapshot(cli)
    with pytest.raises(ValueError) as exc:
        cli.add_command(click.Command("other"), **kwargs)
    assert str(exc.value) == f"Alias {alias!r} is already in use in group 'cli'."
    assert _snapshot(cli) == before


def test_r6_decorator_collision():
    cli = build()
    with pytest.raises(ValueError, match="Alias 'remove' is already in use in group 'cli'."):
        @cli.command(aliases=["remove"])
        def other():
            pass


def test_r7_name_equal_to_existing_alias_rejected():
    cli = build()
    before = _snapshot(cli)
    with pytest.raises(ValueError) as exc:
        cli.add_command(click.Command("ls"))
    assert str(exc.value) == "Command name 'ls' is already used as an alias in group 'cli'."
    assert _snapshot(cli) == before
    with pytest.raises(ValueError) as exc:
        cli.add_command(click.Command("other"), "cfg")
    assert str(exc.value) == "Command name 'cfg' is already used as an alias in group 'cli'."
    assert _snapshot(cli) == before
