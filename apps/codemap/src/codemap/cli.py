"""``codemap``: a JS/TS app's service map and flows, read from its source.

Local, static and offline: it reads files and writes files, and sends nothing anywhere. The one
process it starts is the figure check a person configured, ``CODEMAP_FIGURE_CHECK``.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Annotated, Any

import typer
from opscore.errors import ValidationError
from opscore.output import get_output

from codemap import cases as case_table
from codemap import figures as figure_specs
from codemap import render
from codemap.model import DEFAULT_DEPTH, MODEL_VERSION, App

app = typer.Typer(
    name="codemap",
    help="A JS/TS app's service map and flows, read from its source: offline, nothing sent.",
    no_args_is_help=True,
)

OutOption = Annotated[
    Path | None, typer.Option("-o", "--output", help="Write here instead of stdout.")
]
ModelArgument = Annotated[Path, typer.Argument(help="A model written by `codemap scan`.")]


@app.callback()
def _root(
    json_mode: Annotated[
        bool, typer.Option("--json", help="Emit exactly one JSON envelope on stdout.")
    ] = False,
    quiet: Annotated[bool, typer.Option("--quiet", help="Suppress progress on stderr.")] = False,
) -> None:
    """Options every command shares. `--json` goes before the subcommand."""
    from opscore.output import Output, set_output

    set_output(Output(json_mode=json_mode, quiet=quiet))


def _load(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise ValidationError(f"{path}: no such model; write one with `codemap scan`")
    try:
        model = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValidationError(f"{path}: not JSON ({exc.msg}, line {exc.lineno})") from None
    if not isinstance(model, dict) or model.get("codemap") != MODEL_VERSION:
        raise ValidationError(f"{path}: not a codemap model of version {MODEL_VERSION}")
    return model


def _emit(text: str, data: Any, output: Path | None, what: str) -> None:
    """Write ``text`` to ``output`` or stdout; under --json, ``data`` goes in the envelope."""
    out = get_output()
    if output is not None:
        output.write_text(text, encoding="utf-8")
        out.result({"written": str(output), "what": what}, human=f"Wrote {what} to {output}.")
        return
    if out.json_mode:
        out.result(data)
        return
    sys.stdout.write(text if text.endswith("\n") else text + "\n")


@app.command("scan")
def scan(
    root: Annotated[Path, typer.Argument(help="The app's directory.")],
    output: OutOption = None,
    depth: Annotated[
        int, typer.Option("--depth", help="How many calls deep a flow is followed.", min=0, max=50)
    ] = DEFAULT_DEPTH,
) -> None:
    """Read the app's source and write its model: nodes, edges (each with file:line), flows,
    and what could not be resolved."""
    model = App.scan(root).model(depth)
    for item in model["unresolved"]:
        get_output().step(f"unresolved {item['kind']} at {item['at']}: {item['why']}")
    text = json.dumps(model, indent=2, ensure_ascii=False) + "\n"
    _emit(text, model, output, f"the model of {model['app']} ({len(model['flows'])} flows)")


@app.command("mermaid")
def mermaid(model_path: ModelArgument, output: OutOption = None) -> None:
    """A Mermaid flowchart of the map and a sequence diagram of each flow, as Markdown."""
    model = _load(model_path)
    data = {
        "map": render.flowchart(model),
        "flows": {flow["id"]: render.sequence(flow) for flow in model["flows"]},
    }
    _emit(render.document(model), data, output, "the Mermaid diagrams")


@app.command("figures")
def figures(
    model_path: ModelArgument,
    output: OutOption = None,
    no_validate: Annotated[
        bool, typer.Option("--no-validate", help="Do not run the figure check; say so.")
    ] = False,
    check: Annotated[
        str | None,
        typer.Option(
            "--figure-check", help=f"The check command; else {figure_specs.CHECK_VARIABLE}."
        ),
    ] = None,
) -> None:
    """Figure specs: a graph of the map and a sequence diagram of each flow, each with alt and
    caption, checked by the command in CODEMAP_FIGURE_CHECK."""
    model = _load(model_path)
    specs = figure_specs.figures(model)
    if no_validate:
        note = "not validated: --no-validate"
        get_output().warn(f"figures {note}")
    else:
        command = figure_specs.check_command(check)
        figure_specs.run_check(specs, command)
        note = f"validated by {figure_specs.CHECK_VARIABLE if check is None else '--figure-check'}"
    out = get_output()
    text = json.dumps(specs, indent=2, ensure_ascii=False) + "\n"
    if output is not None:
        output.write_text(text, encoding="utf-8")
        out.result(
            {
                "written": str(output),
                "figures": len(specs),
                "validated": not no_validate,
                "note": note,
            },
            human=f"Wrote {len(specs)} figures to {output} ({note}).",
        )
        return
    if out.json_mode:
        out.result({"figures": specs, "validated": not no_validate, "note": note})
        return
    sys.stdout.write(text)


@app.command("cases")
def cases(
    model_path: ModelArgument,
    flow: Annotated[str, typer.Argument(help="A flow's id or its route, e.g. 'GET /orders/:id'.")],
    output: OutOption = None,
) -> None:
    """A skeleton e2e case table for one flow: one positive case, and for each input absent,
    null, wrong-domain id and malformed."""
    model = _load(model_path)
    found = case_table.find_flow(model, flow)
    rows = case_table.cases(found)
    data = {"flow": found["id"], "route": found["route"], "inputs": found["inputs"], "cases": rows}
    _emit(case_table.markdown(found, rows), data, output, f"{len(rows)} cases of {found['route']}")


def main() -> None:
    """Console-script entry point: the shared runner loads .env and renders errors."""
    from opscore.cli import run

    run(app)
