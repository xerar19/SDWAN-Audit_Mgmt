#!/usr/bin/env python3
"""
SD-WAN Configuration Audit Manager (Proyecto modular)
Punto de entrada principal.
"""

import os
import sys
import argparse
from rich.console import Console
from rich.panel import Panel
from rich.text import Text
from rich.align import Align
from rich import box

# Sastre SDK
from cisco_sdwan.base.rest_api import Rest, RestAPIException

# Módulos internos
from src.config.settings import CONFIG, logger
from src.core.client import VManageClient
from src.core.analyzer import TemplateAnalyzer
from src.core.exporter import DataExporter
from src.ui.renderer import UIRenderer
from src.ui.interactive import display_interactive_results

console = Console()


def _filter_devices(devices, hostname_regex: str | None, include_unreachable: bool):
    import re
    pattern = re.compile(hostname_regex) if hostname_regex else None
    filtered = []
    for d in devices:
        if not include_unreachable and d.reachability != "reachable":
            continue
        if pattern and d.hostname and not pattern.search(d.hostname):
            continue
        filtered.append(d)
    logger.info(f"Dispositivos tras filtro: {len(filtered)}/{len(devices)}")
    return filtered


def _filter_templates(templates, template_regex: str | None):
    import re
    pattern = re.compile(template_regex) if template_regex else None
    ids = set()
    for t in templates:
        name = t.get("templateName") or ""
        if pattern and not pattern.search(name):
            continue
        tid = t.get("templateId")
        if tid:
            ids.add(tid)
    logger.info(f"Templates tras filtro: {len(ids)}/{len(templates)}")
    return ids


def _build_device_template_mapping(client: VManageClient, template_ids, devices):
    """UUID -> template_id usando attachments."""
    mapping = {}
    for tid in template_ids:
        atts = client.fetch_template_attachments(tid)
        for att in atts:
            uuid = att.get("uuid") or att.get("chassisNumber")
            if uuid:
                mapping[uuid] = tid
    logger.info(f"Dispositivos con template asignado: {len(mapping)}")
    return mapping


def run_analysis(api: Rest,
                 include_controllers: bool,
                 template_regex: str | None,
                 device_regex: str | None,
                 baseline_mode: str,
                 baseline_threshold: float,
                 cohort_mode: str,
                 cohort_regex: str | None,
                 include_unreachable: bool):
    """
    Devuelve un dict con:
      - devices
      - device_to_template
      - template_map
      - cohorts (CohortAnalysis por etiqueta)
    """
    client = VManageClient(api)
    analyzer = TemplateAnalyzer(client)

    # 1) inventario
    devices = client.fetch_devices()
    if not devices:
        raise ValueError("No hay dispositivos en el inventario")

    # 2) filtro dispositivos (reachability/hostname)
    devices = _filter_devices(devices, device_regex, include_unreachable)
    if not devices:
        raise ValueError("No hay dispositivos que cumplan los criterios")

    # 3) templates
    templates = client.fetch_device_templates()
    if not templates:
        raise ValueError("No hay Device Templates")

    # 4) filtro templates por regex
    filtered_tids = _filter_templates(templates, template_regex)
    if not filtered_tids:
        raise ValueError("El filtro de templates no coincide con ninguno")

    # 5) mapa de templates (con features)
    template_map = analyzer.build_device_template_map(filtered_tids, include_controllers)
    if not template_map:
        raise ValueError("No hay Device Templates válidos tras el filtrado")

    # 6) mapping dispositivo->template
    device_to_template = _build_device_template_mapping(client, template_map.keys(), devices)

    # 7) quedarnos solo con dispositivos con template asignado
    devices_final = [d for d in devices if d.uuid in device_to_template]
    if not devices_final:
        raise ValueError("Ningún dispositivo tiene Device Template asignado")

    # 8) recortar template_map a los realmente usados
    used_tids = set(device_to_template.values())
    template_map = {tid: t for tid, t in template_map.items() if tid in used_tids}

    # 9) cohortes
    cohorts = analyzer.create_cohorts(template_map.keys(), template_map, mode=cohort_mode, regex_pattern=cohort_regex)

    # 10) análisis por cohorte
    results = analyzer.analyze_cohorts(cohorts, template_map, baseline_mode, baseline_threshold)

    return {
        "devices": devices_final,
        "device_to_template": device_to_template,
        "template_map": template_map,
        "cohorts": results,
        "client": client,          # para lecturas de valores reales
        "analyzer": analyzer,      # por si lo necesitas en UI
        "ui": UIRenderer(analyzer) # render listo
    }


def run_interactive():
    """Modo interactivo completo."""
    # Credenciales / URL
    url = os.getenv("VMANAGE_URL") or os.getenv("VMANAGE_IP") or ""
    if not url:
        from questionary import text
        url = text("vManage URL:", default="https://vmanage.example.com").ask()
    if not url.startswith("http"):
        url = f"https://{url}"

    from questionary import text, password
    username = os.getenv("VMANAGE_USER") or text("Usuario:").ask()
    pwd = os.getenv("VMANAGE_PASSWORD") or password("Password:").ask()
    tenant = os.getenv("VMANAGE_TENANT")

    if not all([url, username, pwd]):
        console.print(Panel(Align.center(Text("Credenciales incompletas", style="bold red")),
                            style="red", border_style="red", box=box.ROUNDED))
        return

    try:
        with Rest(base_url=url, username=username, password=pwd, tenant_name=tenant) as api:
            # Preguntas clave
            import questionary
            include_ctrl = questionary.confirm("¿Incluir controladores (vSmart/vBond/vManage)?", default=False).ask()
            template_regex = questionary.text("Regex para filtrar Device Templates:", default=CONFIG.DEFAULT_TEMPLATE_REGEX).ask()
            device_regex = questionary.text("Regex para filtrar hostnames (vacío = todos):", default="").ask()

            baseline_mode = questionary.select(
                "Método de baseline:",
                choices=[
                    questionary.Choice("majority", value="majority"),
                    questionary.Choice("intersection", value="intersection")
                ],
                default="majority"
            ).ask()

            threshold = CONFIG.DEFAULT_BASELINE_THRESHOLD
            if baseline_mode == "majority":
                thr = questionary.select(
                    "Umbral de mayoría:",
                    choices=["60%", "70%", "80%", "90%", "100%"],
                    default="80%"
                ).ask()
                threshold = int(thr[:-1]) / 100.0

            cohort_mode = questionary.select(
                "Agrupación en cohortes:",
                choices=[
                    questionary.Choice("deviceType", value="deviceType"),
                    questionary.Choice("regex", value="regex"),
                    questionary.Choice("none", value="none"),
                ],
                default="deviceType"
            ).ask()

            cohort_regex = None
            if cohort_mode == "regex":
                cohort_regex = questionary.text("Regex de cohortes (usa grupos de captura si quieres etiquetas):",
                                                default=r"^(AUTH_Site\d+)_").ask()

            console.rule("[bold cyan]INICIANDO ANÁLISIS")
            results = run_analysis(
                api=api,
                include_controllers=include_ctrl,
                template_regex=template_regex or None,
                device_regex=device_regex or None,
                baseline_mode=baseline_mode,
                baseline_threshold=threshold,
                cohort_mode=cohort_mode,
                cohort_regex=cohort_regex,
                include_unreachable=False
            )

            # Mostrar resumen y navegar
            display_interactive_results(results["ui"], results)

            # ¿Exportar?
            if questionary.confirm("¿Exportar resultados?", default=False).ask():
                prefix = questionary.text("Prefijo de archivos:", default="sdwan_audit").ask()
                DataExporter.export_json(results["cohorts"], results["devices"], results["template_map"], f"{prefix}.json")
                DataExporter.export_csv(results["cohorts"], results["template_map"], f"{prefix}.csv")
                console.print(Panel(
                    Align.center(Text(f"Exportación completada:\n{prefix}.json\n{prefix}.csv", style="bold green")),
                    style="dim",
                    border_style="green",
                    box=box.ROUNDED
                ))

            console.rule("[bold green]ANÁLISIS COMPLETADO")

    except RestAPIException as e:
        logger.exception("Error de API")
        console.print(Panel(Align.center(Text(f"Error de API vManage: {e}", style="bold red")),
                            style="red", border_style="red", box=box.ROUNDED))
    except KeyboardInterrupt:
        console.print("\n[yellow]Cancelado por el usuario[/yellow]")
    except Exception as e:
        logger.exception("Error inesperado")
        console.print(Panel(Align.center(Text(f"Error inesperado: {e}", style="bold red")),
                            style="red", border_style="red", box=box.ROUNDED))


def run_non_interactive(args):
    """Modo no-interactivo para CI/CD o scripts."""
    url = os.getenv("VMANAGE_URL") or os.getenv("VMANAGE_IP")
    user = os.getenv("VMANAGE_USER")
    pwd = os.getenv("VMANAGE_PASSWORD")
    tenant = os.getenv("VMANAGE_TENANT")
    if not all([url, user, pwd]):
        console.print("[red]Error: faltan variables de entorno (VMANAGE_URL/USER/PASSWORD)[/red]")
        sys.exit(1)
    if not url.startswith("http"):
        url = f"https://{url}"

    try:
        with Rest(base_url=url, username=user, password=pwd, tenant_name=tenant) as api:
            results = run_analysis(
                api=api,
                include_controllers=args.include_controllers,
                template_regex=args.template_regex,
                device_regex=args.device_regex,
                baseline_mode=args.baseline_mode,
                baseline_threshold=args.baseline_threshold,
                cohort_mode=args.cohort_mode,
                cohort_regex=args.cohort_regex,
                include_unreachable=args.include_unreachable
            )

            console.print("\n[bold green]Análisis Completado[/bold green]\n")
            for label, analysis in results["cohorts"].items():
                console.print(f"[bold cyan]{label}[/bold cyan]  "
                              f"templates={len(analysis.templates)}  "
                              f"baseline={len(analysis.baseline)}  "
                              f"método={analysis.baseline_method}")

            if args.export:
                DataExporter.export_json(results["cohorts"], results["devices"], results["template_map"], f"{args.export}.json")
                DataExporter.export_csv(results["cohorts"], results["template_map"], f"{args.export}.csv")
                console.print(f"[green]Exportado[/green]: {args.export}.json / {args.export}.csv")

    except Exception as e:
        logger.exception("Fallo en modo no-interactivo")
        console.print(f"[red]Error:[/red] {e}")
        sys.exit(1)


def build_arg_parser():
    p = argparse.ArgumentParser(
        description="SD-WAN Configuration Audit Manager - Proyecto modular (valores reales)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Variables de entorno:
  VMANAGE_URL / VMANAGE_IP
  VMANAGE_USER
  VMANAGE_PASSWORD
  VMANAGE_TENANT (opcional)

Ejemplos:
  python -m main
  python -m main --non-interactive --template-regex "^PROD_" --baseline-mode majority --baseline-threshold 0.9 --cohort-mode deviceType --export audit_prod
"""
    )
    p.add_argument("--non-interactive", action="store_true", help="Ejecuta sin TUI (CI/CD)")
    p.add_argument("--template-regex", default=CONFIG.DEFAULT_TEMPLATE_REGEX, help="Regex para filtrar Device Templates")
    p.add_argument("--device-regex", default=None, help="Regex para filtrar hostnames")
    p.add_argument("--include-controllers", action="store_true", help="Incluir vSmart/vBond/vManage")
    p.add_argument("--include-unreachable", action="store_true", help="Incluir dispositivos no alcanzables")
    p.add_argument("--baseline-mode", choices=["majority", "intersection"], default="majority", help="Cálculo de baseline")
    p.add_argument("--baseline-threshold", type=float, default=CONFIG.DEFAULT_BASELINE_THRESHOLD, help="Umbral mayoría (0.0-1.0)")
    p.add_argument("--cohort-mode", choices=["none", "deviceType", "regex"], default="deviceType", help="Agrupación en cohortes")
    p.add_argument("--cohort-regex", default=r"^(AUTH_Site\d+)_", help="Regex de cohortes (si cohort-mode=regex)")
    p.add_argument("--export", default=None, metavar="PREFIX", help="Exporta JSON/CSV con el prefijo dado")
    p.add_argument("--log-level", choices=["DEBUG", "INFO", "WARNING", "ERROR"], default=CONFIG.LOG_LEVEL, help="Nivel de logging")
    return p


def main():
    args = build_arg_parser().parse_args()
    logger.setLevel(getattr(__import__("logging"), args.log_level))

    console.clear()
    console.print(Panel(Align.center(Text("SD-WAN Configuration Audit Manager (modular)", style="bold white")),
                        style="blue", border_style="cyan", box=box.ROUNDED))

    if args.non_interactive:
        run_non_interactive(args)
    else:
        run_interactive()


if __name__ == "__main__":
    main()