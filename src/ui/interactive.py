import questionary
from rich.console import Console
from rich.panel import Panel
from rich.text import Text
from rich.align import Align
from rich.rule import Rule
from rich import box
from rich.console import Group

from src.config.settings import logger

console = Console()

def display_interactive_results(orchestrator, results):
    """Muestra los resultados en modo interactivo con navegación completa (ahora con volver/salir)"""
    devices = results["devices"]
    device_to_template = results["device_to_template"]
    template_map = results["template_map"]
    cohorts = results["cohorts"]

    try:
        console.print("\n")
        from src.ui.renderer import UIRenderer
        ui = UIRenderer(orchestrator.analyzer)

        console.print(ui.render_summary_panel(
            total_devices=len(devices),
            total_templates=len(template_map),
            total_cohorts=len(cohorts),
            baseline_mode=list(cohorts.values())[0].baseline_method if cohorts else "N/A"
        ))

        console.print("\n")
        console.print(ui.render_devices_table(devices, device_to_template, template_map))

        # === Bucle principal de cohortes ===
        for idx, (label, analysis) in enumerate(cohorts.items(), 1):
            console.print("\n")
            console.print(Rule(style="blue"))

            cohort_title = Text()
            cohort_title.append(f"COHORTE {idx}/{len(cohorts)}: ", style="bold cyan")
            cohort_title.append(label, style="bold white")

            cohort_info = Text()
            cohort_info.append(f"Templates: {len(analysis.templates)}  ", style="white")
            cohort_info.append(f"|  Baseline: {len(analysis.baseline)}  ", style="white")
            cohort_info.append(f"|  Método: {analysis.baseline_method}", style="white")

            console.print(Panel(
                Group(Align.center(cohort_title), Text(""), Align.center(cohort_info)),
                style="blue", border_style="cyan", box=box.ROUNDED, expand=True
            ))

            console.print(ui.render_baseline_table(analysis.baseline, analysis.baseline_method, label))
            console.print(ui.render_outliers_table(analysis))

            template_names = sorted([tmpl.name for tmpl in analysis.templates.values()])
            last_choice = None

            # === Bucle de navegación dentro de cohorte ===
            while True:
                choices = (
                    template_names
                    + ["[Comparar 2 Templates]",
                       "[Ver Configuración de Dispositivo]",
                       "[Comparar Configuración de 2 Dispositivos]",
                       "[Volver al resumen]",
                       "[Salir]"]
                )
                default = last_choice if last_choice in choices else choices[0]

                choice = questionary.select(
                    f"\nNavegar Device Templates de '{label}':",
                    choices=choices,
                    default=default
                ).ask()

                if not choice:
                    continue
                if choice == "[Salir]":
                    console.print("\n[red bold]Saliendo del modo interactivo...[/red bold]\n")
                    return
                if choice == "[Volver al resumen]":
                    break

                # === Ver configuración de dispositivo ===
                if choice == "[Ver Configuración de Dispositivo]":
                    device_choices = [
                        f"{d.hostname} ({d.system_ip})"
                        for d in devices
                        if (device_to_template.get(d.uuid) in analysis.templates)
                    ]
                    if not device_choices:
                        console.print("[yellow]No hay dispositivos disponibles[/yellow]")
                        continue

                    device_choice = questionary.select(
                        "Selecciona un dispositivo:",
                        choices=device_choices + ["[Volver]", "[Salir]"]
                    ).ask()

                    if not device_choice or device_choice in ("[Volver]", "[Salir]"):
                        if device_choice == "[Salir]":
                            console.print("\n[red bold]Saliendo...[/red bold]")
                            return
                        continue

                    selected_device = next(
                        (d for d in devices if f"{d.hostname} ({d.system_ip})" == device_choice),
                        None
                    )
                    if not selected_device:
                        continue

                    template_id = device_to_template.get(selected_device.uuid)
                    template = template_map.get(template_id)
                    if not template:
                        continue

                    config_input = orchestrator.client.fetch_device_config_input(template_id, selected_device.uuid)
                    console.print(ui.render_device_config_with_values(selected_device, template, config_input))
                    continue

                # === Comparar configuración de 2 dispositivos ===
                if choice == "[Comparar Configuración de 2 Dispositivos]":
                    device_choices = [
                        f"{d.hostname} ({d.system_ip})"
                        for d in devices
                        if (device_to_template.get(d.uuid) in analysis.templates)
                    ]
                    if len(device_choices) < 2:
                        console.print("[yellow]Se necesitan al menos 2 dispositivos para comparar[/yellow]")
                        continue

                    console.print(Panel(Align.center(Text("COMPARACIÓN DE CONFIGURACIÓN", style="bold white")),
                                        style="blue", border_style="cyan", box=box.ROUNDED))

                    device1_choice = questionary.select(
                        "Selecciona el PRIMER dispositivo (A):",
                        choices=device_choices + ["[Volver]", "[Salir]"]
                    ).ask()
                    if not device1_choice or device1_choice in ("[Volver]", "[Salir]"):
                        if device1_choice == "[Salir]": return
                        continue

                    remaining = [d for d in device_choices if d != device1_choice]
                    device2_choice = questionary.select(
                        "Selecciona el SEGUNDO dispositivo (B):",
                        choices=remaining + ["[Volver]", "[Salir]"]
                    ).ask()
                    if not device2_choice or device2_choice in ("[Volver]", "[Salir]"):
                        if device2_choice == "[Salir]": return
                        continue

                    device1 = next((d for d in devices if f"{d.hostname} ({d.system_ip})" == device1_choice), None)
                    device2 = next((d for d in devices if f"{d.hostname} ({d.system_ip})" == device2_choice), None)
                    if not (device1 and device2):
                        continue

                    t1, t2 = device_to_template.get(device1.uuid), device_to_template.get(device2.uuid)
                    temp1, temp2 = template_map.get(t1), template_map.get(t2)
                    if temp1 and temp2:
                        cfg1 = orchestrator.client.fetch_device_config_input(t1, device1.uuid)
                        cfg2 = orchestrator.client.fetch_device_config_input(t2, device2.uuid)
                        console.print(ui.render_config_comparison_with_values(device1, device2, temp1, temp2, cfg1, cfg2))
                    continue

                # === Comparar 2 templates ===
                if choice == "[Comparar 2 Templates]":
                    if len(template_names) < 2:
                        console.print("[yellow]Se necesitan al menos 2 templates para comparar[/yellow]")
                        continue

                    console.print(Panel(Align.center(Text("MODO COMPARACIÓN", style="bold white")),
                                        style="blue", border_style="cyan", box=box.ROUNDED))

                    t1 = questionary.select("Selecciona el PRIMER template (A):",
                                            choices=template_names + ["[Volver]", "[Salir]"]).ask()
                    if not t1 or t1 in ("[Volver]", "[Salir]"):
                        if t1 == "[Salir]": return
                        continue

                    remaining = [t for t in template_names if t != t1]
                    t2 = questionary.select("Selecciona el SEGUNDO template (B):",
                                            choices=remaining + ["[Volver]", "[Salir]"]).ask()
                    if not t2 or t2 in ("[Volver]", "[Salir]"):
                        if t2 == "[Salir]": return
                        continue

                    id1 = next((tid for tid, tmpl in analysis.templates.items() if tmpl.name == t1), None)
                    id2 = next((tid for tid, tmpl in analysis.templates.items() if tmpl.name == t2), None)
                    if id1 and id2:
                        console.print(ui.render_comparison_table(
                            t1, t2, analysis.feature_sets[id1], analysis.feature_sets[id2]
                        ))
                    continue

                # === Navegar un template específico ===
                last_choice = choice
                template_id = next((tid for tid, tmpl in analysis.templates.items() if tmpl.name == choice), None)
                if template_id:
                    console.print(ui.render_diff_table(choice, analysis.feature_sets[template_id], analysis.baseline))

    except Exception as e:
        logger.exception(f"Error inesperado en modo interactivo: {e}")
        console.print(Panel(Text(f"Error inesperado: {e}", style="red bold")))

