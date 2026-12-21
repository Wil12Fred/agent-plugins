import pytest

# --- the command name in the envelope ---------------------------------------
#
# Every one of these is about a defect that shipped: all four CLIs emitted
# `"command": ""` because the resolver seam existed and nobody used it.


def test_the_resolver_is_the_default_so_a_cli_cannot_forget_it() -> None:
    """Rule: naming the command must not be something each CLI opts into.

    It was opt-in for the whole life of the repository and the take-up was zero.
    """
    from dataclasses import fields

    from opscore.output import Output, click_command_path

    resolver = next(f for f in fields(Output) if f.name == "command_resolver")
    assert resolver.default is click_command_path


def test_outside_a_cli_the_resolver_answers_empty_rather_than_raising() -> None:
    """`opscore` is used by libraries with no CLI; it must not require click."""
    from opscore.output import click_command_path

    assert click_command_path() == ""


def test_the_resolver_finds_the_click_that_typer_actually_vendors() -> None:
    """Rule: look for Typer's vendored click, not only the top-level package.

    Typer stopped depending on `click` as a distribution and vendors it as
    `typer._click`. A resolver that knew only `import click` returned "" inside
    a perfectly working CLI — which is exactly the answer it exists to prevent,
    reintroduced one import line lower down.
    """
    import importlib

    import typer

    app = typer.Typer()
    seen: list[str] = []

    @app.command("read")
    def read() -> None:
        from opscore.output import click_command_path

        seen.append(click_command_path())

    @app.command("write")
    def write() -> None:
        """A second command, so Typer keeps this a group.

        With one command Typer collapses it into the root and `read` is parsed
        as a stray argument — which would have made this test measure argument
        parsing rather than command resolution.
        """

    runner = importlib.import_module("typer.testing").CliRunner()
    result = runner.invoke(app, ["read"])

    assert result.exit_code == 0, result.output
    assert seen == ["read"], "the running command was not resolved"


def test_a_failure_envelope_names_the_command_too() -> None:
    """Rule: the error path names the command, and it is the path that matters.

    The context stack has unwound by the time the entry point renders the
    failure, so the error records its own path at construction — inside the
    command body, which is the only moment it is knowable.
    """
    import importlib

    import typer

    from opscore.errors import NotFoundError

    app = typer.Typer()

    @app.command("read")
    def read() -> None:
        raise NotFoundError("nope")

    @app.command("write")
    def write() -> None:
        """Keeps the app a group; see the note in the test above."""

    captured: list[str] = []
    runner = importlib.import_module("typer.testing").CliRunner()
    try:
        runner.invoke(app, ["read"], catch_exceptions=False)
    except NotFoundError as exc:
        captured.append(exc.command_path)

    assert captured == ["read"]


def test_an_error_raised_outside_a_cli_carries_an_empty_path_not_a_wrong_one() -> None:
    """The control. Without it every assertion above passes on a function that
    always returns the same string."""
    from opscore.errors import ValidationError

    assert ValidationError("no cli here").command_path == ""


# --- values are text, not markup ------------------------------------------------
@pytest.mark.parametrize("text", ["[required] tmux", "see [bold]x[/bold]", "[/nothing]", "a\\[b]"])
def test_a_value_is_printed_as_it_is(text: str, capsys: pytest.CaptureFixture[str]) -> None:
    """Rule: brackets in a message, an answer or a cell are text. Rich read ``[required]`` as a
    style tag and dropped it from the one message that exists to be read."""
    from opscore.errors import ConfigError
    from opscore.output import Output

    for emit in (
        lambda o: o.result({}, human=text),
        lambda o: o.result(text),
        lambda o: o.info(text),
        lambda o: o.warn(text),
        lambda o: o.error(text),
        lambda o: o.step(text),
        lambda o: o.table([{"c": text}]),
        lambda o: o.failure(ConfigError("m", detail=text)),
    ):
        emit(Output())
        shown = capsys.readouterr()
        assert text in shown.out + shown.err


def test_the_labels_of_the_renderer_are_still_styled(capsys: pytest.CaptureFixture[str]) -> None:
    """Control: only values are escaped; the renderer's own ``[yellow]`` is never printed."""
    from opscore.output import Output

    Output().warn("x")
    assert capsys.readouterr().err.strip() == "warning x"


# --- text is not wrapped --------------------------------------------------------
LONG = "a line far longer than the eighty columns Rich assumes when there is no terminal at all"


def test_text_sent_to_a_file_or_a_pipe_is_not_cut(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Rule: what a command prints is the same in a pipe as in a terminal. Rich cut lines at 80
    columns when stdout was not a terminal, inside a JSON string too, and `jiractl adf > f`
    wrote a file that no longer parsed: "Invalid control character"."""
    import json

    from opscore.errors import ConfigError
    from opscore.output import Output

    monkeypatch.delenv("COLUMNS", raising=False)
    document = {"text": LONG}
    Output().result(document, human=json.dumps(document, indent=2))
    assert json.loads(capsys.readouterr().out) == document
    Output().result(document)
    assert json.loads(capsys.readouterr().out) == document
    for emit in (
        lambda o: o.result(LONG),
        lambda o: o.info(LONG),
        lambda o: o.warn(LONG),
        lambda o: o.error(LONG),
        lambda o: o.step(LONG),
        lambda o: o.failure(ConfigError("m", detail=LONG)),
    ):
        emit(Output())
        shown = capsys.readouterr()
        assert LONG in shown.out + shown.err


def test_a_table_still_fits_its_width(capsys: pytest.CaptureFixture[str]) -> None:
    """Control: a table is laid out for a width; only text is left unwrapped."""
    from opscore.output import Output

    Output().table([{"c": LONG}])
    assert LONG not in capsys.readouterr().out
