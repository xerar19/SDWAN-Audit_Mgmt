from rich import box
from rich.console import Console, Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from rich.align import Align
from rich.columns import Columns
from rich.style import Style
from rich.rule import Rule

from src.models.cohort import CohortAnalysis
from src.config.settings import logger

console = Console()

class UIRenderer:
    """Renderiza los elementos visuales Rich (paneles, tablas, comparaciones)."""

    def __init__(self, analyzer):
        self.analyzer = analyzer

    # --------------------------------------------------------------
    # Baseline Table
    # --------------------------------------------------------------
    def render_baseline_table(self, baseline, method, cohort_label):
        title_text = Text(f"Baseline: {cohort_label} ({method})", style="bold cyan")

        if not baseline:
            return Panel(
                Align.center(Text("Baseline vacío\nAjusta el filtro o umbral para continuar", style="bold yellow")),
                title=title_text,
                style="dim",
                border_style="yellow",
                box=box.ROUNDED
            )

        table = Table(
            title=title_text,
            box=box.ROUNDED,
            show_header=True,
            header_style="bold cyan",
            border_style="blue",
            expand=True
        )
        table.add_column("Feature Name", style="white")
        table.add_column("Tipo", style="dim")

        for f in sorted(baseline):
            table.add_row(f, "✓")

        stats_text = Text()
        stats_text.append(f"{len(baseline)} features en baseline\n", style="green")
        stats_text.append(f"({method})", style="dim white")

        return Group(table, Align.center(stats_text))

    # --------------------------------------------------------------
    # Comparación entre templates
    # --------------------------------------------------------------
    def render_comparison_table(self, template1_name, template2_name, features1, features2):
        title_panel = Panel(
            Align.center(Text("Comparación de Templates", style="bold white")),
            style="blue",
            border_style="cyan",
            box=box.ROUNDED
        )

        table = Table(
            box=box.ROUNDED,
            header_style="bold cyan",
            border_style="blue",
            expand=True
        )
        table.add_column("Feature", justify="left")
        table.add_column(f"{template1_name}", justify="center")
        table.add_column(f"{template2_name}", justify="center")

        all_features = sorted(features1 | features2)
        for f in all_features:
            in1, in2 = f in features1, f in features2
            s1 = "✓" if in1 else "-"
            s2 = "✓" if in2 else "-"
            color = "green" if in1 == in2 else "red"
            table.add_row(Text(f, style=color), s1, s2)

        diff = len(all_features) - len(features1 & features2)
        stats_text = Text()
        stats_text.append("✓ Configuraciones idénticas\n", style="bold green")
        stats_text.append(f"Diferencias: {diff}\n", style="bold red")
        stats_text.append(f"Total features: {len(all_features)}", style="dim white")

        stats_panel = Panel(
            Align.center(stats_text),
            style="blue",
            border_style="cyan",
            box=box.ROUNDED,
            title=Text("Estadísticas", style="bold white")
        )

        return Group(title_panel, table, Align.center(stats_panel))

    # --------------------------------------------------------------
    # Comparación de configuraciones con valores reales
    # --------------------------------------------------------------
    def render_config_comparison_with_values(self, device1, device2, template1, template2, config1, config2):
        title_panel = Panel(
            Align.center(Text(f"Comparación de Parámetros: {device1} ↔ {device2}", style="bold white")),
            style="blue",
            border_style="cyan",
            box=box.ROUNDED
        )

        table = Table(
            box=box.ROUNDED,
            show_header=True,
            header_style="bold cyan",
            border_style="blue",
            expand=True
        )
        table.add_column("Parámetro", justify="left")
        table.add_column(f"{device1}", justify="center")
        table.add_column(f"{device2}", justify="center")

        params1, params2 = config1.get("parameters", {}), config2.get("parameters", {})
        all_keys = sorted(set(params1.keys()) | set(params2.keys()))
        diff_count = 0

        for key in all_keys:
            v1, v2 = params1.get(key, "-"), params2.get(key, "-")
            same = v1 == v2
            style = "green" if same else "red"
            if not same:
                diff_count += 1
            table.add_row(Text(key, style=style), str(v1), str(v2))

        stats_text = Text()
        stats_text.append("✓ Comparación completada\n", style="bold green")
        stats_text.append(f"Diferencias: {diff_count}\n", style="bold red")
        stats_text.append(f"Total parámetros: {len(all_keys)}", style="dim white")

        stats_panel = Panel(
            Align.center(stats_text),
            style="blue",
            border_style="cyan",
            box=box.ROUNDED,
            title=Text("Estadísticas", style="bold white")
        )

        return Group(title_panel, table, Align.center(stats_panel))