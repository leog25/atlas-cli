"""Output formatters: human (rich), table, or raw JSON."""

from __future__ import annotations

import json
import sys
from enum import Enum
from typing import Any

from rich.console import Console
from rich.table import Table

console = Console()
err_console = Console(stderr=True)


class Format(str, Enum):
    human = "human"
    json = "json"
    table = "table"


def emit_json(data: Any) -> None:
    json.dump(data, sys.stdout, indent=2, default=str)
    sys.stdout.write("\n")


def emit_table(rows: list[dict[str, Any]], columns: list[str]) -> None:
    if not rows:
        console.print("[dim]no results[/dim]")
        return
    t = Table(show_header=True, header_style="bold")
    for c in columns:
        t.add_column(c)
    for row in rows:
        t.add_row(*[str(row.get(c, "")) for c in columns])
    console.print(t)
