import questionary
from rich.console import Console
from rich.panel import Panel
from rich.text import Text
from rich.align import Align
from rich import box

from src.config.settings import logger

console = Console()

def display_interactive_results(orchestrator, results):
    """Muestra los resultados del análisis de forma interactiva."""
    try:
        console.rule("[bold cyan]Resultados del Análisis")
        for cohort, analysis in results["cohorts"].items():
            console.print(Panel(
                Align.center(Text(f"Cohorte: {cohort} ({analysis.baseline_method})", style="bold white")),
                style="blue", border_style="cyan", box=box.ROUNDED
            ))
            console.print(orchestrator.ui.render_baseline_table(
                analysis.baseline, analysis.baseline_method, cohort
            ))

        if questionary.confirm("¿Deseas comparar dos plantillas?", default=False).ask():
            tnames = list(results["template_map"].keys())
            t1 = questionary.select("Template 1:", choices=tnames).ask()
            t2 = questionary.select("Template 2:", choices=[x for x in tnames if x != t1]).ask()
            f1 = results["template_map"][t1].get_feature_names()
            f2 = results["template_map"][t2].get_feature_names()
            console.print(orchestrator.ui.render_comparison_table(
                results["template_map"][t1].name,
                results["template_map"][t2].name,
                f1, f2
            ))

    except Exception as e:
        logger.exception(f"Error inesperado en modo interactivo: {e}")
        console.print(Panel(Text(f"Error inesperado: {e}", style="red bold")))