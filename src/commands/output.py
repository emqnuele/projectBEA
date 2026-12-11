"""How the commands speak: rich for a person, plain JSON for a script.

Every command hands its result to `emit` along with how to draw it. With
`--json` the drawing is skipped and the data goes to stdout as it is, so
`bea memory people --json | jq` works without anyone parsing a table.
"""

import json
import sys
from typing import Any, Callable, Iterable, List, Optional, Sequence

from rich.console import Console
from rich.markup import escape
from rich.table import Table
from rich.text import Text

console = Console(highlight=False)
errors = Console(stderr=True, highlight=False)

_json = False


def set_json(enabled: bool) -> None:
    global _json
    _json = enabled


def json_mode() -> bool:
    return _json


def emit(data: Any, draw: Optional[Callable[[Any], Any]] = None) -> None:
    if _json or draw is None:
        sys.stdout.write(json.dumps(data, indent=2, ensure_ascii=False, default=str) + "\n")
        return
    draw(data)


def ok(message: str) -> None:
    if not _json:
        console.print(f"[green]✓[/green] {escape(message)}")


def info(message: str) -> None:
    if not _json:
        console.print(f"[dim]{escape(message)}[/dim]")


def warn(message: str) -> None:
    errors.print(f"[yellow]![/yellow] {escape(message)}")


def fail(message: str) -> None:
    errors.print(f"[red]✗[/red] {escape(message)}")


def table(columns: Sequence[str], rows: Iterable[Sequence[Any]], title: str = "") -> None:
    grid = Table(title=title or None, title_justify="left", header_style="bold",
                 show_lines=False, expand=False)
    for column in columns:
        grid.add_column(column, overflow="fold")
    count = 0
    for row in rows:
        grid.add_row(*[_cell(value) for value in row])
        count += 1
    if count == 0:
        info("(nothing)")
        return
    console.print(grid)


def pairs(items: Iterable[Sequence[Any]], title: str = "") -> None:
    """A two-column key/value block."""
    grid = Table(title=title or None, title_justify="left", show_header=False,
                 box=None, pad_edge=False)
    grid.add_column(style="bold cyan", no_wrap=True)
    grid.add_column(overflow="fold")
    for key, value in items:
        grid.add_row(escape(str(key)), _cell(value))
    console.print(grid)


def mark(markup: str) -> Text:
    """A cell that keeps its styling instead of being shown as typed."""
    return Text.from_markup(markup)


def _cell(value: Any) -> Any:
    if isinstance(value, Text):
        return value
    if value is None:
        return "[dim]-[/dim]"
    if value is True:
        return "[green]on[/green]"
    if value is False:
        return "[dim]off[/dim]"
    if isinstance(value, (list, tuple)):
        return escape(", ".join(str(v) for v in value)) if value else "[dim]-[/dim]"
    if isinstance(value, dict):
        return escape(json.dumps(value, ensure_ascii=False))
    return escape(str(value))


def bullets(lines: List[str]) -> None:
    for line in lines:
        console.print(f"  • {escape(line)}")
