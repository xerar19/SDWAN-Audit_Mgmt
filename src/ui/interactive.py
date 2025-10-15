import questionary
from rich.console import Console, Group
from rich.panel import Panel
from rich.text import Text
from rich.align import Align
from rich.rule import Rule
from rich import box

from src.config.settings import logger

console = Console()

# ──────────────────────────────────────────────────────────────────────────────
# Helpers de navegación
# ──────────────────────────────────────────────────────────────────────────────
EXIT = "Salir"
BACK = "Volver"
BACK_MAIN = "Volver menú principal"

def _safe_select(prompt: str, choices: list, default=None):
    """
    Envuelve questionary.select y maneja None/ESC de forma uniforme.
    Devuelve el string elegido o BACK si el usuario cancela.
    """
    try:
        ans = questionary.select(prompt, choices=choices, default=default).ask()
        if ans is None:
            return BACK  # ESC/Enter vacío => tratamos como volver
        return ans
    except KeyboardInterrupt:
        return EXIT

def _select_cohort(cohorts: dict):
    labels = list(cohorts.keys())
    if not labels:
        return None, None
    if len(labels) == 1:
        lbl = labels[0]
    else:
        lbl = _safe_select("Selecciona cohorte:", labels + [BACK, EXIT], default=labels[0])
        if lbl in (BACK, EXIT):
            return lbl, None
    return lbl, cohorts.get(lbl)

def _select_template_in_cohort(analysis):
    names = sorted([t.name for t in analysis.templates.values()])
    if not names:
        return None
    choice = _safe_select("Selecciona Template:", names + [BACK, EXIT], default=names[0])
    return choice

def _select_two_templates_in_cohort(analysis):
    names = sorted([t.name for t in analysis.templates.values()])
    if len(names) < 2:
        return None, None
    t1 = _safe_select("Selecciona el PRIMER template (A):", names + [BACK, EXIT], default=names[0])
    if t1 in (BACK, EXIT):
        return t1, None
    remaining = [n for n in names if n != t1]
    t2 = _safe_select("Selecciona el SEGUNDO template (B):", remaining + [BACK, EXIT], default=remaining[0])
    return t1, t2

def _device_str(d):  # helper de etiqueta
    return f"{d.hostname} ({d.system_ip})"

def _devices_in_cohort(devices, device_to_template, analysis):
    allowed = set(analysis.templates.keys())
    return [d for d in devices if device_to_template.get(d.uuid) in allowed]

def _select_device_in_cohort(devices, device_to_template, analysis, prompt="Selecciona Dispositivo:"):
    devs = _devices_in_cohort(devices, device_to_template, analysis)
    if not devs:
        return None
    options = [_device_str(d) for d in devs]
    choice = _safe_select(prompt, options + [BACK, EXIT], default=options[0])
    if choice in (BACK, EXIT):
        return choice
    return next((d for d in devs if _device_str(d) == choice), None)

def _select_two_devices_in_cohort(devices, device_to_template, analysis):
    devs = _devices_in_cohort(devices, device_to_template, analysis)
    if len(devs) < 2:
        return None, None
    opts = [_device_str(d) for d in devs]
    a = _safe_select("Selecciona el PRIMER dispositivo (A):", opts + [BACK, EXIT], default=opts[0])
    if a in (BACK, EXIT):
        return a, None
    remaining = [o for o in opts if o != a]
    b = _safe_select("Selecciona el SEGUNDO dispositivo (B):", remaining + [BACK, EXIT], default=remaining[0])
    if b in (BACK, EXIT):
        return b, None
    d1 = next(d for d in devs if _device_str(d) == a)
    d2 = next(d for d in devs if _device_str(d) == b)
    return d1, d2

# ──────────────────────────────────────────────────────────────────────────────
# Menú principal estructurado
# ──────────────────────────────────────────────────────────────────────────────
def display_interactive_results(orchestrator, results):
    """TUI jerárquico: 
       1) Analizar (Template | Configuración) 
       2) Comparar (Template | Configuración) 
       3) Salir
    """
    devices = results["devices"]
    device_to_template = results["device_to_template"]
    template_map = results["template_map"]
    cohorts = results["cohorts"]

    from src.ui.renderer import UIRenderer
    ui = UIRenderer(orchestrator.analyzer)

    try:
        # Resumen + inventario al entrar
        console.print("\n")
        console.print(ui.render_summary_panel(
            total_devices=len(devices),
            total_templates=len(template_map),
            total_cohorts=len(cohorts),
            baseline_mode=(list(cohorts.values())[0].baseline_method if cohorts else "N/A")
        ))
        console.print("\n")
        console.print(ui.render_devices_table(devices, device_to_template, template_map))

        # ── Loop principal
        while True:
            console.print("\n")
            console.print(Rule("MENÚ PRINCIPAL", style="cyan"))
            main_choice = _safe_select(
                "¿Qué quieres hacer?",
                ["Analizar", "Comparar", EXIT],
                default="Analizar"
            )
            if main_choice == EXIT:
                console.print("\n[red bold]Saliendo del modo interactivo...[/red bold]\n")
                return

            # ============================
            # 1) ANALIZAR
            # ============================
            if main_choice == "Analizar":
                while True:
                    sub_choice = _safe_select(
                        "Analizar:",
                        ["Template", "Configuración", BACK_MAIN, EXIT],
                        default="Template"
                    )
                    if sub_choice in (BACK_MAIN, EXIT):
                        if sub_choice == EXIT:
                            console.print("\n[red bold]Saliendo...[/red bold]\n")
                            return
                        break  # volver al menú principal

                    # 1.1) Analizar → Template
                    if sub_choice == "Template":
                        lbl, analysis = _select_cohort(cohorts)
                        if lbl in (BACK, EXIT) or analysis is None:
                            if lbl == EXIT:
                                console.print("\n[red bold]Saliendo...[/red bold]\n")
                                return
                            continue

                        # Mostrar baseline y outliers de esa cohorte
                        console.print("\n")
                        console.print(ui.render_baseline_table(analysis.baseline, analysis.baseline_method, lbl))
                        console.print(ui.render_outliers_table(analysis))

                        tname = _select_template_in_cohort(analysis)
                        if tname in (BACK, EXIT) or not tname:
                            if tname == EXIT:
                                console.print("\n[red bold]Saliendo...[/red bold]\n")
                                return
                            continue

                        # ID del template y diff
                        tid = next((tid for tid, t in analysis.templates.items() if t.name == tname), None)
                        if tid:
                            console.print("\n")
                            console.print(ui.render_diff_table(
                                tname,
                                analysis.feature_sets[tid],
                                analysis.baseline
                            ))
                        continue  # permanecer en Analizar

                    # 1.2) Analizar → Configuración (un dispositivo)
                    if sub_choice == "Configuración":
                        lbl, analysis = _select_cohort(cohorts)
                        if lbl in (BACK, EXIT) or analysis is None:
                            if lbl == EXIT:
                                console.print("\n[red bold]Saliendo...[/red bold]\n")
                                return
                            continue

                        sel = _select_device_in_cohort(devices, device_to_template, analysis)
                        if sel in (BACK, EXIT) or sel is None:
                            if sel == EXIT:
                                console.print("\n[red bold]Saliendo...[/red bold]\n")
                                return
                            continue

                        template_id = device_to_template.get(sel.uuid)
                        template = template_map.get(template_id)
                        if not template:
                            console.print("[yellow]No se encontró el template del dispositivo seleccionado[/yellow]")
                            continue

                        cfg = orchestrator.client.fetch_device_config_input(template_id, sel.uuid)
                        console.print("\n")
                        console.print(ui.render_device_config_with_values(sel, template, cfg))
                        continue  # permanecer en Analizar

            # ============================
            # 2) COMPARAR
            # ============================
            if main_choice == "Comparar":
                while True:
                    sub_choice = _safe_select(
                        "Comparar:",
                        ["Template", "Configuración", BACK_MAIN, EXIT],
                        default="Template"
                    )
                    if sub_choice in (BACK_MAIN, EXIT):
                        if sub_choice == EXIT:
                            console.print("\n[red bold]Saliendo...[/red bold]\n")
                            return
                        break  # volver a menú principal

                    # 2.1) Comparar → Template (A vs B)
                    if sub_choice == "Template":
                        lbl, analysis = _select_cohort(cohorts)
                        if lbl in (BACK, EXIT) or analysis is None:
                            if lbl == EXIT:
                                console.print("\n[red bold]Saliendo...[/red bold]\n")
                                return
                            continue

                        t1, t2 = _select_two_templates_in_cohort(analysis)
                        if t1 in (BACK, EXIT) or not t1 or not t2:
                            if t1 == EXIT or t2 == EXIT:
                                console.print("\n[red bold]Saliendo...[/red bold]\n")
                                return
                            continue

                        id1 = next((tid for tid, t in analysis.templates.items() if t.name == t1), None)
                        id2 = next((tid for tid, t in analysis.templates.items() if t.name == t2), None)
                        if id1 and id2:
                            console.print("\n")
                            console.print(ui.render_comparison_table(
                                t1, t2,
                                analysis.feature_sets[id1],
                                analysis.feature_sets[id2]
                            ))
                        continue  # permanecer en Comparar

                    # 2.2) Comparar → Configuración (dispositivo A vs B)
                    if sub_choice == "Configuración":
                        lbl, analysis = _select_cohort(cohorts)
                        if lbl in (BACK, EXIT) or analysis is None:
                            if lbl == EXIT:
                                console.print("\n[red bold]Saliendo...[/red bold]\n")
                                return
                            continue

                        d1, d2 = _select_two_devices_in_cohort(devices, device_to_template, analysis)
                        if d1 in (BACK, EXIT) or not d1 or not d2:
                            if d1 == EXIT or d2 == EXIT:
                                console.print("\n[red bold]Saliendo...[/red bold]\n")
                                return
                            continue

                        t1 = device_to_template.get(d1.uuid)
                        t2 = device_to_template.get(d2.uuid)
                        temp1 = template_map.get(t1)
                        temp2 = template_map.get(t2)
                        if not (temp1 and temp2):
                            console.print("[yellow]No se encontraron templates de uno o ambos dispositivos[/yellow]")
                            continue

                        cfg1 = orchestrator.client.fetch_device_config_input(t1, d1.uuid)
                        cfg2 = orchestrator.client.fetch_device_config_input(t2, d2.uuid)

                        console.print("\n")
                        console.print(ui.render_config_comparison_with_values(
                            d1, d2, temp1, temp2, cfg1, cfg2
                        ))
                        continue  # permanecer en Comparar

    except Exception as e:
        logger.exception(f"Error inesperado en modo interactivo: {e}")
        console.print(Panel(Text(f"Error inesperado: {e}", style="red bold")))