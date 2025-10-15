#!/usr/bin/env python3
"""
SD-WAN Configuration Audit Manager
===================================

Herramienta profesional para auditoría de Device Templates y Feature Templates en vManage/Sastre.
Versión modular con TODAS las funcionalidades del monolítico incluyendo acceso a valores reales.

Autor: Network Automation Team
Versión: 2.1.0
"""

import os
import sys
import argparse
from rich.console import Console
from rich.panel import Panel
from rich.text import Text
from rich.align import Align
from rich import box
from rich.rule import Rule
import questionary

# Sastre SDK
from cisco_sdwan.base.rest_api import Rest, RestAPIException

# Módulos internos
from src.config.settings import CONFIG, logger
from src.core.orchestrator import SDWANAuditOrchestrator
from src.core.exporter import DataExporter
from src.ui.renderer import UIRenderer
from src.ui.interactive import display_interactive_results

console = Console()


def run_interactive_mode():
    """Modo interactivo con TUI completo"""
    console.clear()
    
    # Banner simple
    banner_text = Text()
    banner_text.append("SD-WAN Configuration Audit Manager\n", style="bold white")
    banner_text.append("v2.1.0\n", style="dim white")
    banner_text.append("Auditoría con Valores Reales de Configuración", style="cyan")
    
    console.print(Panel(
        Align.center(banner_text),
        style="blue",
        border_style="cyan",
        box=box.ROUNDED,
        expand=True
    ))
    
    # Obtener credenciales
    url = os.getenv("VMANAGE_URL") or os.getenv("VMANAGE_IP")
    if not url:
        url = questionary.text(
            "vManage URL:",
            default="https://vmanage.example.com"
        ).ask()
    
    if not url.startswith("http"):
        url = f"https://{url}"
    
    username = os.getenv("VMANAGE_USER") or questionary.text("Usuario:").ask()
    password = os.getenv("VMANAGE_PASSWORD") or questionary.password("Password:").ask()
    tenant = os.getenv("VMANAGE_TENANT")
    
    if not all([url, username, password]):
        console.print("[red]Credenciales incompletas. Abortando.[/red]")
        return
    
    try:
        api_kwargs = {"base_url": url, "username": username, "password": password}
        if tenant:
            api_kwargs["tenant_name"] = tenant
        
        with Rest(**api_kwargs) as api:
            orchestrator = SDWANAuditOrchestrator(api)
            
            # Configuración interactiva
            console.print("\n[bold cyan]Configuración de Análisis[/bold cyan]\n")
            
            include_ctrl = questionary.confirm(
                "¿Incluir controladores (vSmart/vBond/vManage)?",
                default=False
            ).ask()
            
            template_regex = questionary.text(
                "Regex para filtrar Device Templates:",
                default=CONFIG.DEFAULT_TEMPLATE_REGEX
            ).ask()
            
            device_regex = questionary.text(
                "Regex para filtrar hostnames (vacío = todos):",
                default=""
            ).ask()
            
            baseline_mode_choice = questionary.select(
                "Método de cálculo de baseline:",
                choices=[
                    questionary.Choice("Mayoría (configurable)", value="majority"),
                    questionary.Choice("Intersección exacta", value="intersection")
                ]
            ).ask()
            
            baseline_threshold = CONFIG.DEFAULT_BASELINE_THRESHOLD
            if baseline_mode_choice == "majority":
                threshold_choice = questionary.select(
                    "Umbral de mayoría:",
                    choices=["60%", "70%", "80%", "90%", "100%"],
                    default="80%"
                ).ask()
                baseline_threshold = int(threshold_choice[:-1]) / 100.0
            
            cohort_choice = questionary.select(
                "¿Agrupar análisis por cohortes?",
                choices=[
                    questionary.Choice("No agrupar", value="none"),
                    questionary.Choice("Por tipo de dispositivo (deviceType)", value="deviceType"),
                    questionary.Choice("Por regex personalizado", value="regex")
                ],
                default="deviceType"
            ).ask()
            
            cohort_regex = None
            if cohort_choice == "regex":
                cohort_regex = questionary.text(
                    "Regex para agrupar (usa paréntesis para grupo de captura):",
                    default=r"^(AUTH_Site\d+)_"
                ).ask()
            
            # Ejecutar análisis
            console.print("\n")
            console.print(Rule("INICIANDO ANÁLISIS", style="cyan"))
            console.print("")
            
            results = orchestrator.run_analysis(
                include_controllers=include_ctrl,
                template_regex=template_regex or None,
                device_regex=device_regex or None,
                baseline_mode=baseline_mode_choice,
                baseline_threshold=baseline_threshold,
                cohort_mode=cohort_choice,
                cohort_regex=cohort_regex,
                include_unreachable=False
            )
            
            # Mostrar resultados
            display_interactive_results(orchestrator, results)
            
            # Exportar
            if questionary.confirm("\n¿Exportar resultados?", default=False).ask():
                export_prefix = questionary.text(
                    "Prefijo de archivos:",
                    default="sdwan_audit"
                ).ask()
                
                orchestrator.exporter.export_json(
                    results["cohorts"],
                    results["devices"],
                    results["template_map"],
                    f"{export_prefix}.json"
                )
                orchestrator.exporter.export_csv(
                    results["cohorts"],
                    results["template_map"],
                    f"{export_prefix}.csv"
                )
                
                success_text = Text()
                success_text.append("Exportación Completada\n\n", style="bold green")
                success_text.append(f"{export_prefix}.json\n", style="cyan")
                success_text.append(f"{export_prefix}.csv", style="cyan")
                
                console.print("\n")
                from src.ui.renderer import safe_panel
                console.print(
                    safe_panel(
                        Align.center(success_text),
                        style="dim",
                        border_style="green",
                        box=box.ROUNDED,
                        title="Archivos Generados",
                        title_style="bold green",
                    )
                )

            # Mensaje final
            console.print("\n")
            console.print(Rule(style="green"))
            console.print(Align.center(Text("ANÁLISIS COMPLETADO EXITOSAMENTE", style="bold green")))
            console.print(Rule(style="green"))
            console.print("")
    
    except RestAPIException as e:
        console.print(f"\n[red]Error de API vManage:[/red] {e}")
        logger.exception("Error de API")
    except KeyboardInterrupt:
        console.print("\n[yellow]Proceso cancelado por el usuario.[/yellow]")
    except Exception as e:
        console.print(f"\n[red]Error inesperado:[/red] {e}")
        logger.exception("Error inesperado")


def run_non_interactive_mode(args):
    """Modo no-interactivo para scripts/CI-CD"""
    url = os.getenv("VMANAGE_URL") or os.getenv("VMANAGE_IP")
    username = os.getenv("VMANAGE_USER")
    password = os.getenv("VMANAGE_PASSWORD")
    tenant = os.getenv("VMANAGE_TENANT")
    
    if not all([url, username, password]):
        console.print("[red]Error: Credenciales no configuradas en variables de entorno[/red]")
        console.print("Requerido: VMANAGE_URL (o VMANAGE_IP), VMANAGE_USER, VMANAGE_PASSWORD")
        sys.exit(1)
    
    if not url.startswith("http"):
        url = f"https://{url}"
    
    try:
        api_kwargs = {"base_url": url, "username": username, "password": password}
        if tenant:
            api_kwargs["tenant_name"] = tenant
        
        with Rest(**api_kwargs) as api:
            orchestrator = SDWANAuditOrchestrator(api)
            
            logger.info("Ejecutando en modo no-interactivo")
            
            results = orchestrator.run_analysis(
                include_controllers=args.include_controllers,
                template_regex=args.template_regex,
                device_regex=args.device_regex,
                baseline_mode=args.baseline_mode,
                baseline_threshold=args.baseline_threshold,
                cohort_mode=args.cohort_mode,
                cohort_regex=args.cohort_regex,
                include_unreachable=args.include_unreachable
            )
            
            # Mostrar resumen
            console.print("\n[bold green]Análisis Completado[/bold green]\n")
            
            for label, analysis in results["cohorts"].items():
                console.print(f"\n[bold cyan]Cohorte: {label}[/bold cyan]")
                console.print(f"  Templates: {len(analysis.templates)}")
                console.print(f"  Baseline: {len(analysis.baseline)} features")
                console.print(f"  Método: {analysis.baseline_method}")
                
                outliers = analysis.calculate_outliers()[:5]
                if outliers:
                    console.print("  Top 5 outliers:")
                    for dev, name in outliers:
                        console.print(f"    - {name}: {dev} desviaciones")
            
            # Exportar
            if args.export:
                orchestrator.exporter.export_json(
                    results["cohorts"],
                    results["devices"],
                    results["template_map"],
                    f"{args.export}.json"
                )
                orchestrator.exporter.export_csv(
                    results["cohorts"],
                    results["template_map"],
                    f"{args.export}.csv"
                )
                console.print(f"\n[green]Resultados exportados:[/green] {args.export}.{{json,csv}}")
    
    except Exception as e:
        console.print(f"\n[red]Error:[/red] {e}")
        logger.exception("Error en modo no-interactivo")
        sys.exit(1)


def main():
    """Punto de entrada principal"""
    parser = argparse.ArgumentParser(
        description="SD-WAN Configuration Audit Manager - Análisis con Valores Reales de Parámetros",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Ejemplos de uso:

  Modo interactivo (recomendado):
    python -m src.main

  Modo no-interactivo con configuración por defecto:
    python -m src.main --non-interactive

  Análisis personalizado con exportación:
    python -m src.main --non-interactive \\
        --template-regex "^PROD_" \\
        --baseline-mode majority \\
        --baseline-threshold 0.9 \\
        --cohort-mode deviceType \\
        --export prod_audit_2024

Variables de entorno requeridas:
  VMANAGE_URL o VMANAGE_IP     URL o IP de vManage
  VMANAGE_USER                 Usuario de vManage
  VMANAGE_PASSWORD             Password de vManage
  VMANAGE_TENANT (opcional)    Tenant de vManage
        """
    )
    
    parser.add_argument(
        "--non-interactive",
        action="store_true",
        help="Ejecutar en modo no-interactivo (para scripts/CI-CD)"
    )
    
    parser.add_argument(
        "--template-regex",
        default=CONFIG.DEFAULT_TEMPLATE_REGEX,
        help=f"Regex para filtrar Device Templates (default: {CONFIG.DEFAULT_TEMPLATE_REGEX})"
    )
    parser.add_argument(
        "--device-regex",
        default=None,
        help="Regex para filtrar dispositivos por hostname"
    )
    parser.add_argument(
        "--include-controllers",
        action="store_true",
        help="Incluir controladores (vSmart/vBond/vManage) en el análisis"
    )
    parser.add_argument(
        "--include-unreachable",
        action="store_true",
        help="Incluir dispositivos no alcanzables"
    )
    
    parser.add_argument(
        "--baseline-mode",
        choices=["majority", "intersection"],
        default="majority",
        help="Método de cálculo de baseline (default: majority)"
    )
    parser.add_argument(
        "--baseline-threshold",
        type=float,
        default=CONFIG.DEFAULT_BASELINE_THRESHOLD,
        help=f"Umbral para baseline de mayoría, 0.0-1.0 (default: {CONFIG.DEFAULT_BASELINE_THRESHOLD})"
    )
    
    parser.add_argument(
        "--cohort-mode",
        choices=["none", "deviceType", "regex"],
        default="deviceType",
        help="Método de agrupación en cohortes (default: deviceType)"
    )
    parser.add_argument(
        "--cohort-regex",
        default=r"^(AUTH_Site\d+)_",
        help="Regex para agrupar en cohortes (solo si cohort-mode=regex)"
    )
    
    parser.add_argument(
        "--export",
        default=None,
        metavar="PREFIX",
        help="Prefijo para exportar resultados a JSON/CSV (ej: 'audit_2024')"
    )
    
    parser.add_argument(
        "--log-level",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        default="INFO",
        help="Nivel de logging (default: INFO)"
    )
    
    args = parser.parse_args()
    
    # Configurar nivel de logging
    import logging
    logging.getLogger("sdwan_audit").setLevel(getattr(logging, args.log_level))
    
    # Ejecutar modo apropiado
    try:
        if args.non_interactive:
            run_non_interactive_mode(args)
        else:
            run_interactive_mode()
    except KeyboardInterrupt:
        console.print("\n[yellow]Proceso interrumpido por el usuario[/yellow]")
        sys.exit(0)
    except Exception as e:
        console.print(f"\n[red]Error fatal:[/red] {e}")
        logger.exception("Error fatal")
        sys.exit(1)


if __name__ == "__main__":
    main()
