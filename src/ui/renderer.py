from rich import box
from rich.console import Console, Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from rich.align import Align
from rich.columns import Columns
from src.models.cohort import CohortAnalysis
from src.models.device import Device
from src.models.device_template import DeviceTemplate
from src.config.settings import logger
import json
from typing import List, Dict, Set, Any

console = Console()


# === Función auxiliar retrocompatible ===
def safe_panel(*args, title=None, title_style=None, **kwargs):
    """Crea un Panel de Rich con soporte para title_style opcional"""
    panel = Panel(*args, title=title, **kwargs)
    if title_style:
        try:
            panel.title_style = title_style
        except Exception:
            pass
    return panel


class UIRenderer:
    """Renderizador de interfaces para Rich"""

    def __init__(self, analyzer):
        self.analyzer = analyzer

    # -------------------------------------------------------------------------
    def print_header(self, title: str):
        console.print(
            Panel(
                Text(title, justify="center", style="bold white"),
                style="blue",
                border_style="cyan",
                expand=True,
            )
        )

    # -------------------------------------------------------------------------
    def render_devices_table(
        self,
        devices: List[Device],
        device_to_template: Dict[str, str],
        template_map: Dict[str, DeviceTemplate],
        title: str = "Inventario de Dispositivos",
    ) -> Table:
        table = Table(
            title=title,
            box=box.ROUNDED,
            expand=True,
            show_header=True,
            header_style="bold cyan",
            border_style="blue",
        )
        table.title_style = "bold cyan"
        table.add_column("Hostname", style="white")
        table.add_column("System-IP", style="cyan", justify="center")
        table.add_column("Site", style="white", justify="center", width=8)
        table.add_column("Device Template", style="white")
        table.add_column("Status", justify="center", width=10)

        for device in sorted(devices, key=lambda d: d.hostname or ""):
            template_id = device_to_template.get(device.uuid)
            if not template_id:
                continue
            template_name = template_map.get(
                template_id, DeviceTemplate("", "?", "", [])
            ).name
            status = (
                Text("ONLINE", style="green")
                if device.is_reachable()
                else Text("OFFLINE", style="red")
            )
            table.add_row(
                device.hostname or "-",
                device.system_ip or "-",
                device.site_id or "-",
                template_name,
                status,
            )
        return table

    # -------------------------------------------------------------------------
    def render_baseline_table(self, baseline: Set[str], method: str, cohort_label: str):
        title = f"Baseline: {cohort_label} ({method})"
        if not baseline:
            return safe_panel(
                Align.center(
                    Text("Baseline vacío\n", style="bold yellow")
                    + Text("Ajusta el filtro o umbral para continuar", style="dim white")
                ),
                title=title,
                title_style="bold yellow",
                style="dim",
                border_style="yellow",
                box=box.ROUNDED,
            )
        table = Table(
            box=box.ROUNDED,
            expand=True,
            show_header=True,
            header_style="bold cyan",
            border_style="blue",
            title=title,
        )
        table.title_style = "bold cyan"
        table.add_column("Feature Template", style="white")
        table.add_column("Warning", justify="center", width=8, style="yellow")
        table.add_column("Status", style="dim white", width=12)
        for feature in sorted(baseline):
            warning = "WARNING" if self.analyzer.is_suspicious_feature(feature) else ""
            status = "CHECK" if warning else "STANDARD"
            table.add_row(feature, warning, status)
        stats_text = Text()
        stats_text.append(f"Total: ", style="dim white")
        stats_text.append(f"{len(baseline)}", style="bold white")
        stats_text.append(" feature templates", style="dim white")
        return Group(table, Align.right(stats_text))

    # -------------------------------------------------------------------------
    def render_diff_table(
        self, template_name: str, feature_set: Set[str], baseline: Set[str]
    ) -> Group:
        common = sorted(feature_set & baseline)
        only_template = sorted(feature_set - baseline)
        missing = sorted(baseline - feature_set)
        title = f"Análisis: {template_name}"
        table = Table(
            box=box.ROUNDED,
            expand=True,
            show_header=True,
            border_style="blue",
            title=title,
        )
        table.title_style = "bold cyan"
        table.add_column("EN BASELINE", style="green")
        table.add_column("EXTRAS", style="yellow")
        table.add_column("FALTANTES", style="red")
        for i in range(max(len(common), len(only_template), len(missing))):
            col1 = common[i] if i < len(common) else ""
            col2 = only_template[i] if i < len(only_template) else ""
            col3 = missing[i] if i < len(missing) else ""
            if col2 and self.analyzer.is_suspicious_feature(col2):
                col2 = Text(col2 + " [!]", style="bold yellow")
            table.add_row(col1, col2, col3)
        return Group(table, self._create_stats_panel(common, only_template, missing))

    # -------------------------------------------------------------------------
    def _create_stats_panel(self, common, only_template, missing):
        total = len(common) + len(only_template)
        baseline_total = len(common) + len(missing)
        compliance = (len(common) / baseline_total * 100) if baseline_total else 0
        if compliance >= 90:
            color, status = "green", "EXCELENTE"
        elif compliance >= 75:
            color, status = "yellow", "BUENO"
        elif compliance >= 50:
            color, status = "yellow", "ACEPTABLE"
        else:
            color, status = "red", "CRÍTICO"
        stats_text = Text()
        stats_text.append("Estadísticas\n\n", style="bold white")
        stats_text.append(f"Compliance: {compliance:.1f}% ", style=f"bold {color}")
        stats_text.append(f"[{status}]\n\n", style=color)
        stats_text.append(f"Comunes: {len(common)}  ", style="green")
        stats_text.append(f"Extras: {len(only_template)}  ", style="yellow")
        stats_text.append(f"Faltantes: {len(missing)}", style="red")
        return Panel(
            Align.center(stats_text),
            style="dim",
            border_style=color,
            box=box.ROUNDED,
        )

    # -------------------------------------------------------------------------
    def render_outliers_table(
        self, analysis: CohortAnalysis, top_n: int = 10
    ) -> Group:
        outliers = analysis.calculate_outliers()[:top_n]
        if not outliers:
            return safe_panel(
                Align.center(Text("No hay outliers detectados", style="bold green")),
                title="Outliers",
                title_style="bold green",
                style="dim",
                border_style="green",
                box=box.ROUNDED,
            )
        title = f"Top Outliers - {analysis.label}"
        table = Table(
            box=box.ROUNDED,
            expand=True,
            show_header=True,
            header_style="bold cyan",
            border_style="red",
            title=title,
        )
        table.title_style = "bold red"
        table.add_column("#", justify="right", style="white", width=5)
        table.add_column("Device Template", style="white")
        table.add_column("Desviaciones", justify="center", style="red", width=14)
        table.add_column("Severidad", justify="center", width=12)
        max_dev = max((dev for dev, _ in outliers), default=1)
        for rank, (deviation, name) in enumerate(outliers, 1):
            pct = (deviation / max_dev * 100) if max_dev > 0 else 0
            if pct >= 80:
                sev, color = "CRÍTICO", "red"
            elif pct >= 50:
                sev, color = "ALTO", "yellow"
            elif pct >= 25:
                sev, color = "MEDIO", "yellow"
            else:
                sev, color = "BAJO", "green"
            table.add_row(str(rank), name, str(deviation), Text(sev, style=color))
        summary = Text()
        summary.append(f"Total Templates: {len(analysis.templates)}\n", style="white")
        summary.append(f"Desviación Promedio: {sum(dev for dev, _ in outliers)/len(outliers):.1f}", style="red")
        return Group(table, Align.right(Panel(summary, style="dim", box=box.ROUNDED)))

    # -------------------------------------------------------------------------
    def render_comparison_table(
        self,
        template1_name: str,
        template2_name: str,
        features1: Set[str],
        features2: Set[str],
    ) -> Group:
        """Comparación entre dos Device Templates"""
        common = sorted(features1 & features2)
        only1 = sorted(features1 - features2)
        only2 = sorted(features2 - features1)
        total_unique = len(features1 | features2)
        similarity = (len(common) / total_unique * 100) if total_unique else 0

        title_panel = safe_panel(
            Align.center(
                Text("Comparación de Templates\n\n", style="bold white")
                + Text(f"A: {template1_name}\n", style="cyan")
                + Text(f"B: {template2_name}", style="white")
            ),
            style="blue",
            border_style="cyan",
            box=box.ROUNDED,
            title="Modo Comparación",
            title_style="bold cyan",
        )

        table = Table(
            box=box.ROUNDED,
            expand=True,
            show_header=True,
            border_style="blue",
            show_lines=True,
        )
        table.add_column("COMUNES", style="white", header_style="bold cyan", width=30)
        table.add_column(f"SOLO A", style="cyan", header_style="bold cyan", width=35)
        table.add_column(f"SOLO B", style="white", header_style="bold cyan", width=35)
        max_rows = max(len(common), len(only1), len(only2))
        for i in range(max_rows):
            col1 = common[i] if i < len(common) else ""
            col2 = only1[i] if i < len(only1) else ""
            col3 = only2[i] if i < len(only2) else ""
            table.add_row(col1, col2, col3)

        stats = Text()
        stats.append("Análisis de Similitud\n\n", style="bold white")
        stats.append(f"Similitud: {similarity:.1f}%\n\n", style="cyan")
        stats.append(f"Comunes: {len(common)}\n", style="white")
        stats.append(f"Solo A: {len(only1)}\n", style="cyan")
        stats.append(f"Solo B: {len(only2)}", style="white")

        stats_panel = safe_panel(
            Align.center(stats),
            style="blue",
            border_style="cyan",
            box=box.ROUNDED,
            title="Estadísticas",
            title_style="bold white",
        )
        return Group(title_panel, Text(""), table, Text(""), stats_panel)

    # -------------------------------------------------------------------------
    def render_summary_panel(
        self, total_devices: int, total_templates: int, total_cohorts: int, baseline_mode: str
    ) -> Group:
        col1 = Panel(
            Align.center(Text(str(total_devices), style="bold cyan") + Text("\nDispositivos", style="dim white")),
            style="dim",
            border_style="cyan",
            box=box.ROUNDED,
        )
        col2 = Panel(
            Align.center(Text(str(total_templates), style="bold white") + Text("\nTemplates", style="dim white")),
            style="dim",
            border_style="blue",
            box=box.ROUNDED,
        )
        col3 = Panel(
            Align.center(Text(str(total_cohorts), style="bold white") + Text("\nCohortes", style="dim white")),
            style="dim",
            border_style="blue",
            box=box.ROUNDED,
        )
        method_panel = Panel(
            Align.center(Text("Método de Baseline\n", style="bold white") + Text(baseline_mode, style="cyan")),
            style="dim",
            border_style="blue",
            box=box.ROUNDED,
        )
        title_panel = Panel(
            Align.center(Text("Resumen Ejecutivo del Análisis", style="bold white")),
            style="blue",
            border_style="cyan",
            box=box.ROUNDED,
        )
        return Group(Text(""), title_panel, Text(""), Columns([col1, col2, col3], equal=True, expand=True), Text(""), method_panel, Text(""))

    
    # -------------------------------------------------------------------------
    def render_device_config_with_values(
        self,
        device: Device,
        template: DeviceTemplate,
        config_input: Dict[str, Any]
    ) -> Group:
        """
        Renderiza la configuración REAL de un dispositivo con valores de parámetros
        """
        title_text = Text()
        title_text.append("Configuración del Dispositivo (Valores Reales)\n", style="bold cyan")
        title_text.append(f"Dispositivo: ", style="dim white")
        title_text.append(f"{device.hostname}", style="bold white")
        title_text.append(f" ({device.system_ip})\n", style="white")
        title_text.append(f"Template: ", style="dim white")
        title_text.append(f"{template.name}", style="white")

        title_panel = safe_panel(
            Align.center(title_text),
            style="blue",
            border_style="cyan",
            box=box.ROUNDED
        )

        # Obtener parámetros
        parameters = config_input.get("parameters", {}) or {}

        if not parameters:
            return Group(
                title_panel,
                safe_panel(
                    Align.center(Text("No se pudieron obtener los parámetros de configuración", style="yellow")),
                    style="dim",
                    border_style="yellow",
                    box=box.ROUNDED
                )
            )

        # Tabla de parámetros de configuración
        params_table = Table(
            title="Parámetros de Configuración (Valores Reales)",
            box=box.ROUNDED,
            show_header=True,
            header_style="bold cyan",
            border_style="blue",
            expand=True,
            show_lines=True
        )
        params_table.title_style = "bold cyan"

        params_table.add_column("Parámetro", style="white", no_wrap=False, width=40)
        params_table.add_column("Valor", style="cyan", no_wrap=False, width=50)
        params_table.add_column("Tipo", style="dim white", justify="center", width=10)

        for param_name, param_value in sorted(parameters.items()):
            if isinstance(param_value, (dict, list)):
                value_str = json.dumps(param_value, indent=2)
                if len(value_str) > 100:
                    value_str = value_str[:100] + "..."
                value_display = Text(value_str, style="cyan")
            elif param_value is None:
                value_display = Text("(vacío)", style="dim")
            else:
                value_display = Text(str(param_value), style="cyan")

            params_table.add_row(
                param_name,
                value_display,
                type(param_value).__name__
            )

        # Tabla de Feature Templates
        features_table = Table(
            title="Feature Templates Aplicados",
            box=box.ROUNDED,
            show_header=True,
            header_style="bold cyan",
            border_style="blue",
            expand=True
        )
        features_table.title_style = "bold white"

        features_table.add_column("#", justify="right", style="dim white", width=5)
        features_table.add_column("Feature Template", style="white", no_wrap=False, width=50)
        features_table.add_column("Tipo", style="cyan", no_wrap=False, width=25)

        for idx, (feature_name, feature_type) in enumerate(template.feature_templates, 1):
            features_table.add_row(
                str(idx),
                feature_name,
                feature_type or "N/A"
            )

        # Estadísticas
        stats_text = Text()
        stats_text.append(f"Total Parámetros: ", style="dim white")
        stats_text.append(f"{len(parameters)}\n", style="bold white")
        stats_text.append(f"Total Feature Templates: ", style="dim white")
        stats_text.append(f"{len(template.feature_templates)}\n", style="bold white")
        stats_text.append(f"Device Type: ", style="dim white")
        stats_text.append(f"{template.device_type}", style="cyan")

        stats_panel = Panel(
            Align.center(stats_text),
            style="dim",
            border_style="blue",
            box=box.ROUNDED
        )

        return Group(
            title_panel,
            Text(""),
            params_table,
            Text(""),
            features_table,
            Text(""),
            stats_panel
        )


    # -------------------------------------------------------------------------
    def render_config_comparison_with_values(
        self,
        device1: Device,
        device2: Device,
        template1: DeviceTemplate,
        template2: DeviceTemplate,
        config1: Dict[str, Any],
        config2: Dict[str, Any]
    ) -> Group:
        """
        Compara los VALORES REALES de configuración entre dos dispositivos
        """
        title_text = Text()
        title_text.append("Comparación de Configuración (Valores Reales)\n\n", style="bold cyan")
        title_text.append("Dispositivo A: ", style="dim white")
        title_text.append(f"{device1.hostname} ({device1.system_ip})\n", style="cyan")
        title_text.append("Template A: ", style="dim white")
        title_text.append(f"{template1.name}\n\n", style="cyan")
        title_text.append("Dispositivo B: ", style="dim white")
        title_text.append(f"{device2.hostname} ({device2.system_ip})\n", style="white")
        title_text.append("Template B: ", style="dim white")
        title_text.append(f"{template2.name}", style="white")

        title_panel = safe_panel(
            Align.center(title_text),
            style="blue",
            border_style="cyan",
            box=box.ROUNDED
        )

        # Obtener parámetros
        params1 = (config1 or {}).get("parameters", {}) or {}
        params2 = (config2 or {}).get("parameters", {}) or {}

        if not params1 and not params2:
            return Group(
                title_panel,
                safe_panel(
                    Align.center(Text("No se pudieron obtener los parámetros de configuración", style="yellow")),
                    style="dim",
                    border_style="yellow"
                )
            )

        # Conjuntos de claves
        all_params = set(params1.keys()) | set(params2.keys())
        common_params = set(params1.keys()) & set(params2.keys())
        only_device1 = set(params1.keys()) - set(params2.keys())
        only_device2 = set(params2.keys()) - set(params1.keys())

        # Parámetros con valores diferentes
        different_values = []
        for p in sorted(common_params):
            if params1[p] != params2[p]:
                different_values.append(p)

        # Tabla de diferencias
        diff_table = None
        if different_values or only_device1 or only_device2:
            diff_table = Table(
                title="Diferencias en Parámetros",
                box=box.ROUNDED,
                show_header=True,
                header_style="bold white",
                border_style="yellow",
                expand=True,
                show_lines=True
            )
            diff_table.title_style = "bold yellow"

            diff_table.add_column("Parámetro", style="white", no_wrap=False, width=30)
            diff_table.add_column(f"Valor A\n{device1.hostname}", style="cyan", no_wrap=False, width=35)
            diff_table.add_column(f"Valor B\n{device2.hostname}", style="white", no_wrap=False, width=35)
            diff_table.add_column("Estado", justify="center", style="yellow", width=12)

            def _fmt(v):
                s = json.dumps(v) if isinstance(v, (dict, list)) else str(v)
                if len(s) > 60:
                    s = s[:57] + "..."
                return s

            for p in sorted(different_values):
                diff_table.add_row(p, _fmt(params1[p]), _fmt(params2[p]), Text("DIFERENTE", style="bold yellow"))

            for p in sorted(only_device1):
                diff_table.add_row(p, _fmt(params1[p]), Text("(ausente)", style="dim"), Text("SOLO A", style="cyan"))

            for p in sorted(only_device2):
                diff_table.add_row(p, Text("(ausente)", style="dim"), _fmt(params2[p]), Text("SOLO B", style="white"))

        # Tabla de parámetros comunes e iguales (resumen)
        same_params = [p for p in common_params if p not in different_values]
        same_table = None
        if same_params:
            same_table = Table(
                title=f"Parámetros Comunes Idénticos ({len(same_params)} total)",
                box=box.ROUNDED,
                show_header=True,
                header_style="bold white",
                border_style="green",
                expand=True
            )
            same_table.title_style = "bold green"

            same_table.add_column("#", justify="right", style="dim white", width=5)
            same_table.add_column("Parámetro", style="white", no_wrap=False, width=35)
            same_table.add_column("Valor", style="green", no_wrap=False, width=50)

            for idx, p in enumerate(sorted(same_params)[:20], 1):
                v = params1[p]
                s = json.dumps(v) if isinstance(v, (dict, list)) else str(v)
                if len(s) > 60:
                    s = s[:57] + "..."
                same_table.add_row(str(idx), p, s)

            if len(same_params) > 20:
                same_table.caption = f"(Mostrando 20 de {len(same_params)})"

        # Estadísticas
        total_params = len(all_params)
        total_diffs = len(different_values) + len(only_device1) + len(only_device2)
        similarity = ((total_params - total_diffs) / total_params * 100) if total_params else 0

        stats_text = Text()
        stats_text.append("Estadísticas de Comparación\n\n", style="bold white")
        stats_text.append(f"Total Parámetros únicos: ", style="dim white")
        stats_text.append(f"{total_params}\n", style="white")
        stats_text.append(f"Parámetros idénticos: ", style="dim white")
        stats_text.append(f"{len(same_params)} ", style="green")
        stats_text.append(f"({similarity:.1f}%)\n\n", style="dim green")

        if total_diffs > 0:
            stats_text.append(f"Total Diferencias: ", style="dim white")
            stats_text.append(f"{total_diffs}\n", style="bold yellow")
            stats_text.append(f"  - Valores diferentes: ", style="dim white")
            stats_text.append(f"{len(different_values)}\n", style="yellow")
            stats_text.append(f"  - Solo en A: ", style="dim white")
            stats_text.append(f"{len(only_device1)}\n", style="cyan")
            stats_text.append(f"  - Solo en B: ", style="dim white")
            stats_text.append(f"{len(only_device2)}", style="white")
        else:
            stats_text.append("\n", style="dim white")
            stats_text.append("✓ Configuraciones idénticas", style="bold green")

        stats_panel = safe_panel(
            Align.center(stats_text),
            style="blue",
            border_style="cyan",
            box=box.ROUNDED,
            title="Estadísticas",
            title_style="bold white"
        )

        parts = [title_panel, Text("")]
        if diff_table:
            parts += [diff_table, Text("")]
        else:
            parts += [
                safe_panel(
                    Align.center(Text("No se encontraron diferencias\nAmbos dispositivos tienen parámetros idénticos", style="bold green")),
                    style="dim",
                    border_style="green",
                    box=box.ROUNDED
                ),
                Text("")
            ]
        if same_table:
            parts += [same_table, Text("")]
        parts.append(stats_panel)

        return Group(*parts)