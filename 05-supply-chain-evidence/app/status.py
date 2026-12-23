"""Print a service status table. Only here to have something to package."""

from rich.console import Console
from rich.table import Table

table = Table("service", "state")
table.add_row("web", "ok")
table.add_row("worker", "ok")
Console().print(table)
