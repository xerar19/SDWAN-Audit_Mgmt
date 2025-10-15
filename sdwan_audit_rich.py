#!/usr/bin/env python3
"""
SD-WAN Configuration Audit Manager
===================================

Herramienta profesional para auditoría de Device Templates y Feature Templates en vManage/Sastre.

Características principales:
- Análisis comparativo de plantillas por cohortes (deviceType o regex personalizado)
- Cálculo de baseline por mayoría o intersección exacta
- Modo interactivo (TUI) y no-interactivo (CLI/CI-CD)
- Detección de outliers y desviaciones
- Exportación a JSON/CSV para análisis posterior
- Navegación intuitiva con memoria de última selección
- **ACCESO A VALORES REALES DE PARÁMETROS DE CONFIGURACIÓN**

Autor: Network Automation Team
Versión: 2.1.0
"""

import os
import re
import sys
import json
import csv
import math
import logging
import argparse
from pathlib import Path
from collections import Counter, defaultdict
from typing import Dict, List, Tuple, Set, Iterable, Optional, Any
from dataclasses import dataclass, asdict
from tempfile import TemporaryDirectory

# Dependencias externas
try:
    from dotenv import load_dotenv
    load_dotenv(".env")
except ImportError:
    pass

from rich import box
from rich.console import Console, Group
from rich.table import Table
from rich.panel import Panel
from rich.text import Text
from rich.prompt import Prompt
from rich.logging import RichHandler
from rich.align import Align
from rich.columns import Columns
from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn, TaskProgressColumn, TimeElapsedColumn
from rich.tree import Tree
from rich.rule import Rule
from rich.live import Live
from rich.layout import Layout
from rich.style import Style
import questionary

from cisco_sdwan.base.rest_api import Rest, RestAPIException
from cisco_sdwan.tasks.implementation import TaskBackup, BackupArgs

# ==================== CONFIGURACIÓN Y CONSTANTES ====================

@dataclass
class Config:
    """Configuración centralizada de la aplicación"""
    # Tipos de dispositivo considerados controladores
    CONTROLLER_TYPES: Set[str] = None
    
    # Regex por defecto para filtrar Device Templates
    DEFAULT_TEMPLATE_REGEX: str = r"^AUTH_Site(?:[1-6][0-9]{2}|700|1000)_"
    
    # Umbral por defecto para baseline de mayoría
    DEFAULT_BASELINE_THRESHOLD: float = 0.80
    
    # Regex para detectar nombres sospechosos en Feature Templates
    SUSPICIOUS_NAME_PATTERN: str = r"(OnDemand|Spoke|Backup|Temp|Test)"
    
    # Configuración de logging
    LOG_LEVEL: str = os.getenv("LOG_LEVEL") or "INFO"
    LOG_FILE: Optional[str] = os.getenv("LOG_FILE") or "sdwan_audit.log"
    
    def __post_init__(self):
        if self.CONTROLLER_TYPES is None:
            self.CONTROLLER_TYPES = {"vsmart", "vbond", "vmanage"}


# Instancia global de configuración
CONFIG = Config()

# Setup de logging
logging.basicConfig(
    level=getattr(logging, CONFIG.LOG_LEVEL),
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    handlers=[
        RichHandler(rich_tracebacks=True, markup=True),
        logging.FileHandler(CONFIG.LOG_FILE) if CONFIG.LOG_FILE else logging.NullHandler()
    ]
)
logger = logging.getLogger("sdwan_audit")

# Console para output rich
console = Console()


# ==================== MODELOS DE DATOS ====================

@dataclass
class Device:
    """Representación de un dispositivo en el inventario"""
    uuid: str
    hostname: str
    system_ip: str
    model: str
    site_id: str
    reachability: str
    
    def is_reachable(self) -> bool:
        return self.reachability == "reachable"


@dataclass
class DeviceTemplate:
    """Representación de un Device Template"""
    template_id: str
    name: str
    device_type: str
    feature_templates: List[Tuple[str, str]]  # (name, type)
    
    def get_feature_names(self) -> Set[str]:
        """Retorna solo los nombres de Feature Templates"""
        return {name for name, _ in self.feature_templates}


@dataclass
class CohortAnalysis:
    """Resultados de análisis para una cohorte"""
    label: str
    baseline: Set[str]
    baseline_method: str
    templates: Dict[str, DeviceTemplate]
    feature_sets: Dict[str, Set[str]]
    
    def calculate_outliers(self) -> List[Tuple[int, str]]:
        """Calcula dispositivos con más desviaciones respecto al baseline"""
        scores = []
        for tid, feature_set in self.feature_sets.items():
            deviation = len(feature_set ^ self.baseline)  # Diferencia simétrica
            template_name = self.templates[tid].name
            scores.append((deviation, template_name))
        return sorted(scores, key=lambda x: (-x[0], x[1]))


# ==================== CLIENTE API vMANAGE ====================

class VManageClient:
    """Cliente para interactuar con la API de vManage"""
    
    def __init__(self, api: Rest):
        self.api = api
        self._feature_index_cache: Optional[Dict[str, Tuple[str, str]]] = None
    
    def fetch_devices(self) -> List[Device]:
        """Obtiene el inventario completo de dispositivos"""
        with console.status("[cyan]Obteniendo inventario de dispositivos...", spinner="dots") as status:
            try:
                response = self.api.get("device")
                data = response.get("data", []) if isinstance(response, dict) else (response or [])
                
                devices = []
                with Progress(
                    SpinnerColumn(),
                    TextColumn("[progress.description]{task.description}"),
                    BarColumn(),
                    TaskProgressColumn(),
                    console=console
                ) as progress:
                    task = progress.add_task("[cyan]Procesando dispositivos...", total=len(data))
                    
                    for item in data:
                        try:
                            device = Device(
                                uuid=item.get("uuid") or item.get("chassisNumber") or "",
                                hostname=item.get("host-name") or item.get("hostname") or "",
                                system_ip=item.get("system-ip") or "",
                                model=item.get("device-model") or item.get("model") or "",
                                site_id=item.get("site-id") or item.get("siteId") or "",
                                reachability=item.get("reachability", "unknown")
                            )
                            devices.append(device)
                        except Exception as e:
                            logger.warning(f"Error procesando dispositivo: {e}")
                        finally:
                            progress.advance(task)
                
                logger.info(f"{len(devices)} dispositivos obtenidos")
                console.print(f"[green]✓[/green] {len(devices)} dispositivos obtenidos")
                return devices
                
            except RestAPIException as e:
                logger.error(f"Error al obtener dispositivos: {e}")
                raise
    
    def fetch_device_templates(self) -> List[Dict[str, Any]]:
        """Obtiene todos los Device Templates"""
        with console.status("[cyan]Obteniendo Device Templates...", spinner="dots"):
            try:
                response = self.api.get("template", "device")
                data = response.get("data", []) if isinstance(response, dict) else (response or [])
                logger.info(f"{len(data)} Device Templates obtenidos")
                console.print(f"[green]✓[/green] {len(data)} Device Templates obtenidos")
                return data
            except RestAPIException as e:
                logger.error(f"Error al obtener Device Templates: {e}")
                raise
    
    def fetch_template_object(self, template_id: str) -> Dict[str, Any]:
        """Obtiene el objeto completo de un Device Template"""
        try:
            return self.api.get("template", "device", "object", template_id)
        except RestAPIException as e:
            logger.error(f"Error al obtener template {template_id}: {e}")
            raise
    
    def fetch_template_attachments(self, template_id: str) -> List[Dict[str, Any]]:
        """Obtiene los dispositivos asociados a un Device Template"""
        try:
            response = self.api.get("template", "device", "config", "attached", template_id)
            return response.get("data", []) if isinstance(response, dict) else (response or [])
        except RestAPIException as e:
            logger.warning(f"No se pudieron obtener attachments para template {template_id}: {e}")
            return []
    
    def get_feature_index(self) -> Dict[str, Tuple[str, str]]:
        """
        Obtiene índice completo de Feature Templates
        Retorna: {featureId: (name, type)}
        """
        if self._feature_index_cache is not None:
            return self._feature_index_cache
        
        with console.status("[cyan]Construyendo índice de Feature Templates...", spinner="dots"):
            try:
                response = self.api.get("template", "feature")
                data = response.get("data", []) if isinstance(response, dict) else (response or [])
                
                index = {}
                for feature in data:
                    feature_id = feature.get("templateId") or feature.get("id")
                    name = feature.get("name") or feature.get("templateName") or feature_id
                    feature_type = feature.get("templateType") or feature.get("type") or ""
                    
                    if feature_id:
                        index[feature_id] = (name, feature_type)
                
                self._feature_index_cache = index
                logger.info(f"{len(index)} Feature Templates indexados")
                console.print(f"[green]✓[/green] {len(index)} Feature Templates indexados")
                return index
                
            except RestAPIException as e:
                logger.error(f"Error al obtener Feature Templates: {e}")
                raise
    

    def fetch_device_config_input(self, template_id: str, device_uuid: str) -> dict:
        """
        Obtiene los parámetros reales del dispositivo desde vManage (endpoint /template/device/config/input),
        adaptado al formato moderno (con 'header' y 'data').
        """
        import json, logging
        from datetime import datetime
        from pathlib import Path

        logger = logging.getLogger(__name__)

        try:
            payload = {"templateId": template_id, "deviceIds": [device_uuid]}
            resp = self.api.post(payload, "template/device/config/input")

            # Guardar respuesta cruda para depuración
            out_path = Path(f"/tmp/vmanage_input_{device_uuid}_{datetime.now().strftime('%H%M%S')}.json")
            out_path.write_text(json.dumps(resp, indent=2))
            logger.info(f"Respuesta cruda guardada en {out_path}")

            header = resp.get("header", {})
            data_list = resp.get("data", [])
            if not data_list:
                logger.warning(f"No se recibieron parámetros para {device_uuid}")
                return {}

            device_data = data_list[0]  # normalmente solo 1 dispositivo

            # Construir el mapeo clave interna -> título legible
            title_map = {
                col["property"]: col.get("title", col["property"])
                for col in header.get("columns", [])
            }

            # Filtrar y traducir los parámetros (ignorando campos genéricos como csv-status)
            params = {}
            for key, value in device_data.items():
                if key.startswith("csv-"):
                    continue  # columnas de control
                title = title_map.get(key, key)
                params[title] = value

            result = {
                "uuid": device_uuid,
                "template_id": template_id,
                "param_count": len(params),
                "parameters": params,
                "json_file": str(out_path),
            }

            logger.info(f"✅ {len(params)} parámetros obtenidos para {device_uuid}")
            return result

        except Exception as e:
            logger.exception(f"Error procesando parámetros desde vManage: {e}")
            return {}

    
    def fetch_attached_config(self, template_id: str, device_uuid: str) -> Dict[str, Any]:
        """
        Obtiene la configuración completa attached de un dispositivo
        Incluye la config generada con los valores aplicados
        """
        try:
            with console.status(f"[cyan]Obteniendo configuración attached...", spinner="dots"):
                # Primero obtener la lista de attachments
                attachments = self.fetch_template_attachments(template_id)
                
                # Buscar nuestro dispositivo
                device_attachment = None
                for att in attachments:
                    if att.get("uuid") == device_uuid or att.get("chassisNumber") == device_uuid:
                        device_attachment = att
                        break
                
                if not device_attachment:
                    logger.warning(f"Dispositivo {device_uuid} no encontrado en attachments")
                    return {}
                
                # Obtener el config attached específico
                # Esto nos da la configuración ya renderizada con los valores
                response = self.api.get(
                    "template", "device", "config", "config", device_uuid
                )
                
                if isinstance(response, dict):
                    return {
                        "config": response.get("config", ""),
                        "template_id": template_id,
                        "device_uuid": device_uuid,
                        "attachment_info": device_attachment
                    }
                
                return {}
                
        except RestAPIException as e:
            logger.warning(f"Error al obtener attached config: {e}")
            return {}
        except Exception as e:
            logger.error(f"Error procesando attached config: {e}")
            return {}
    
    def fetch_feature_template_values(self, feature_template_id: str, device_uuid: str, template_id: str) -> Dict[str, Any]:
        """
        Obtiene los valores específicos de un Feature Template para un dispositivo
        """
        try:
            # Obtener el objeto completo del feature template
            response = self.api.get("template", "feature", "object", feature_template_id)
            
            if not isinstance(response, dict):
                return {}
            
            # Obtener la definición del template
            template_definition = response.get("templateDefinition", {})
            
            # Obtener los valores de input del dispositivo
            device_config = self.fetch_device_config_input(template_id, device_uuid)
            device_params = device_config.get("parameters", {})
            
            # Parsear la definición y extraer valores
            parsed_values = self._parse_template_definition(template_definition, device_params)
            
            return {
                "feature_template_id": feature_template_id,
                "template_name": response.get("templateName", ""),
                "template_type": response.get("templateType", ""),
                "values": parsed_values,
                "device_uuid": device_uuid
            }
            
        except Exception as e:
            logger.error(f"Error obteniendo valores del feature template: {e}")
            return {}
    
    def _parse_template_definition(self, definition: Dict[str, Any], device_params: Dict[str, Any]) -> Dict[str, Any]:
        """
        Parsea la definición de un template y extrae los valores aplicados
        """
        parsed = {}
        
        def extract_values(obj, path=""):
            """Recursivamente extrae valores del template"""
            if isinstance(obj, dict):
                for key, value in obj.items():
                    current_path = f"{path}.{key}" if path else key
                    
                    # Si es un vipValue, extraer el valor
                    if key == "vipValue":
                        if isinstance(value, str) and value.startswith("{{") and value.endswith("}}"):
                            # Es una variable, buscar en device_params
                            var_name = value[2:-2].strip()
                            if var_name in device_params:
                                parsed[current_path] = {
                                    "variable": var_name,
                                    "value": device_params[var_name],
                                    "type": "variable"
                                }
                            else:
                                parsed[current_path] = {
                                    "variable": var_name,
                                    "value": None,
                                    "type": "variable"
                                }
                        else:
                            # Es un valor directo
                            parsed[current_path] = {
                                "value": value,
                                "type": "direct"
                            }
                    
                    # Continuar recursión
                    elif isinstance(value, (dict, list)):
                        extract_values(value, current_path)
            
            elif isinstance(obj, list):
                for idx, item in enumerate(obj):
                    current_path = f"{path}[{idx}]"
                    extract_values(item, current_path)
        
        extract_values(definition)
        return parsed


# ==================== MOTOR DE ANÁLISIS ====================

class TemplateAnalyzer:
    """Motor principal de análisis de templates"""
    
    def __init__(self, client: VManageClient):
        self.client = client
        self.suspicious_pattern = re.compile(CONFIG.SUSPICIOUS_NAME_PATTERN, re.IGNORECASE)
    
    def build_device_template_map(
        self,
        template_ids: Set[str],
        include_controllers: bool = False
    ) -> Dict[str, DeviceTemplate]:
        """
        Construye un mapa completo de Device Templates con sus Feature Templates
        """
        logger.info("Construyendo mapa de Device Templates...")
        feature_index = self.client.get_feature_index()
        template_map = {}
        
        for tid in template_ids:
            try:
                obj = self.client.fetch_template_object(tid)
                name = obj.get("templateName", "")
                device_type = (obj.get("deviceType") or "").lower()
                
                # Filtrar controladores si es necesario
                if not include_controllers and device_type in CONFIG.CONTROLLER_TYPES:
                    logger.debug(f"Excluyendo controlador: {name}")
                    continue
                
                # Extraer Feature Templates
                general_templates = obj.get("generalTemplates", []) or []
                features = []
                
                for gen_tmpl in general_templates:
                    fid = gen_tmpl.get("templateId") or gen_tmpl.get("id")
                    fname = gen_tmpl.get("templateName") or gen_tmpl.get("name")
                    ftype = gen_tmpl.get("templateType") or ""
                    
                    # Resolver nombre desde índice si es necesario
                    if (not fname or fname == fid) and fid in feature_index:
                        fname, resolved_type = feature_index[fid]
                        if not ftype:
                            ftype = resolved_type
                    
                    features.append((fname or fid or "UNKNOWN", ftype))
                
                template_map[tid] = DeviceTemplate(
                    template_id=tid,
                    name=name,
                    device_type=device_type,
                    feature_templates=features
                )
                
            except Exception as e:
                logger.warning(f"Error procesando template {tid}: {e}")
                continue
        
        logger.info(f"{len(template_map)} Device Templates procesados")
        return template_map
    
    def calculate_baseline(
        self,
        feature_sets: Dict[str, Set[str]],
        mode: str = "majority",
        threshold: float = 0.80
    ) -> Tuple[Set[str], str]:
        """
        Calcula el baseline de Feature Templates
        
        Args:
            feature_sets: Diccionario {template_id: set_of_features}
            mode: 'majority' o 'intersection'
            threshold: Umbral para modo mayoría (0.0-1.0)
        
        Returns:
            (baseline_set, descripción_método)
        """
        if not feature_sets:
            return set(), "conjunto vacío"
        
        if mode == "intersection":
            logger.info("Calculando baseline por intersección exacta...")
            baseline = set.intersection(*feature_sets.values()) if feature_sets else set()
            return baseline, "intersección exacta"
        
        # Modo mayoría
        logger.info(f"Calculando baseline por mayoría (≥{int(threshold*100)}%)...")
        counter = Counter()
        for feature_set in feature_sets.values():
            counter.update(feature_set)
        
        total_templates = len(feature_sets)
        min_occurrences = max(1, int(math.ceil(threshold * total_templates - 1e-9)))
        
        baseline = {feature for feature, count in counter.items() if count >= min_occurrences}
        return baseline, f"mayoría ≥ {int(threshold*100)}%"
    
    def create_cohorts(
        self,
        template_ids: Iterable[str],
        template_map: Dict[str, DeviceTemplate],
        mode: str = "deviceType",
        regex_pattern: Optional[str] = None
    ) -> Dict[str, List[str]]:
        """
        Agrupa Device Templates en cohortes
        
        Args:
            template_ids: IDs de templates a agrupar
            template_map: Mapa de templates
            mode: 'deviceType', 'regex' o 'none'
            regex_pattern: Patrón regex para modo 'regex'
        
        Returns:
            {cohort_label: [template_ids]}
        """
        cohorts = defaultdict(list)
        
        if mode == "none":
            cohorts["all"] = list(template_ids)
            return dict(cohorts)
        
        if mode == "deviceType":
            logger.info("Agrupando por deviceType...")
            for tid in template_ids:
                device_type = template_map[tid].device_type or "unknown"
                cohorts[device_type].append(tid)
        
        elif mode == "regex":
            if not regex_pattern:
                logger.warning("Modo regex sin patrón, usando 'all'")
                cohorts["all"] = list(template_ids)
                return dict(cohorts)
            
            logger.info(f"Agrupando por regex: {regex_pattern}")
            try:
                pattern = re.compile(regex_pattern)
                for tid in template_ids:
                    name = template_map[tid].name
                    match = pattern.search(name or "")
                    
                    if match:
                        # Usar primer grupo de captura si existe, sino el match completo
                        label = match.group(1) if match.groups() else match.group(0)
                    else:
                        label = "no-match"
                    
                    cohorts[label].append(tid)
            except re.error as e:
                logger.error(f"Regex inválido: {e}")
                cohorts["all"] = list(template_ids)
        
        logger.info(f"{len(cohorts)} cohortes creadas")
        return dict(cohorts)
    
    def analyze_cohorts(
        self,
        cohorts: Dict[str, List[str]],
        template_map: Dict[str, DeviceTemplate],
        baseline_mode: str = "majority",
        baseline_threshold: float = 0.80
    ) -> Dict[str, CohortAnalysis]:
        """
        Analiza cada cohorte y calcula su baseline
        """
        logger.info("Analizando cohortes...")
        results = {}
        
        for label, template_ids in cohorts.items():
            # Construir sets de features para esta cohorte
            feature_sets = {
                tid: template_map[tid].get_feature_names()
                for tid in template_ids
            }
            
            # Calcular baseline
            baseline, method = self.calculate_baseline(
                feature_sets,
                mode=baseline_mode,
                threshold=baseline_threshold
            )
            
            # Crear análisis
            analysis = CohortAnalysis(
                label=label,
                baseline=baseline,
                baseline_method=method,
                templates={tid: template_map[tid] for tid in template_ids},
                feature_sets=feature_sets
            )
            
            results[label] = analysis
            logger.info(f"  Cohorte '{label}': {len(template_ids)} templates, "
                       f"{len(baseline)} features en baseline")
        
        return results
    
    def is_suspicious_feature(self, feature_name: str) -> bool:
        """Detecta si un Feature Template tiene nombre sospechoso"""
        return bool(self.suspicious_pattern.search(feature_name))


# ==================== INTERFAZ DE USUARIO ====================

class UIRenderer:
    """Renderizador de interfaces para Rich"""
    
    def __init__(self, analyzer: TemplateAnalyzer):
        self.analyzer = analyzer
    
    def print_header(self, title: str):
        """Imprime un encabezado destacado"""
        console.print(Panel(
            Text(title, justify="center", style="bold white"),
            style="blue",
            border_style="cyan",
            expand=True
        ))
    
    def render_devices_table(
        self,
        devices: List[Device],
        device_to_template: Dict[str, str],
        template_map: Dict[str, DeviceTemplate],
        title: str = "Inventario de Dispositivos"
    ) -> Table:
        """Renderiza tabla de dispositivos con diseño sobrio"""
        table = Table(
            title=title, 
            box=box.ROUNDED,
            expand=True,
            show_header=True,
            header_style="bold cyan",
            border_style="blue",
            title_style="bold cyan"
        )
        
        table.add_column("Hostname", style="white", no_wrap=False)
        table.add_column("System-IP", style="cyan", justify="center")
        table.add_column("Site", style="white", justify="center", width=8)
        table.add_column("Device Template", style="white", no_wrap=False)
        table.add_column("Status", justify="center", width=10)
        
        sorted_devices = sorted(devices, key=lambda d: d.hostname or "")
        
        for device in sorted_devices:
            template_id = device_to_template.get(device.uuid)
            if not template_id:
                continue
            
            template_name = template_map.get(template_id, DeviceTemplate("", "?", "", [])).name
            
            # Status simple
            if device.is_reachable():
                status = Text("ONLINE", style="green")
            else:
                status = Text("OFFLINE", style="red")
            
            table.add_row(
                device.hostname or "-",
                device.system_ip or "-",
                device.site_id or "-",
                template_name,
                status
            )
        
        return table
    
    def render_baseline_table(
        self,
        baseline: Set[str],
        method: str,
        cohort_label: str
    ) -> Table | Panel:
        """Renderiza tabla de baseline con diseño profesional"""
        title = f"Baseline: {cohort_label} ({method})"
        
        if not baseline:
            return Panel(
                Align.center(
                    Text("Baseline vacío\n", style="bold yellow") +
                    Text("Ajusta el filtro o umbral para continuar", style="dim white")
                ),
                title=title,
                title_style="bold yellow",
                style="dim",
                border_style="yellow",
                box=box.ROUNDED
            )
        
        table = Table(
            box=box.ROUNDED,
            expand=True,
            show_header=True,
            header_style="bold cyan",
            border_style="blue",
            title=title,
            title_style="bold cyan"
        )
        
        table.add_column("Feature Template", style="white", no_wrap=False)
        table.add_column("Warning", justify="center", width=8, style="yellow")
        table.add_column("Status", style="dim white", width=12)
        
        sorted_baseline = sorted(baseline)
        for feature in sorted_baseline:
            warning = "WARNING" if self.analyzer.is_suspicious_feature(feature) else ""
            status = "STANDARD" if not warning else "CHECK"
            
            table.add_row(feature, warning, status)
        
        stats_text = Text()
        stats_text.append(f"Total: ", style="dim white")
        stats_text.append(f"{len(baseline)}", style="bold white")
        stats_text.append(" feature templates", style="dim white")
        
        return Group(table, Align.right(stats_text))
    
    def render_diff_table(
        self,
        template_name: str,
        feature_set: Set[str],
        baseline: Set[str]
    ) -> Group:
        """Renderiza tabla de diferencias con diseño limpio"""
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
            title_style="bold cyan"
        )
        
        table.add_column("EN BASELINE", style="green", no_wrap=False, header_style="bold cyan")
        table.add_column("EXTRAS", style="yellow", no_wrap=False, header_style="bold cyan")
        table.add_column("FALTANTES", style="red", no_wrap=False, header_style="bold cyan")
        
        max_rows = max(len(common), len(only_template), len(missing))
        
        for i in range(max_rows):
            col1 = common[i] if i < len(common) else ""
            col2 = only_template[i] if i < len(only_template) else ""
            col3 = missing[i] if i < len(missing) else ""
            
            # Marcar features sospechosos
            if col2 and self.analyzer.is_suspicious_feature(col2):
                col2 = Text(col2 + " [!]", style="bold yellow")
            
            table.add_row(col1, col2, col3)
        
        # Panel de estadísticas
        stats_panel = self._create_stats_panel(common, only_template, missing)
        
        return Group(table, stats_panel)
    
    def render_comparison_table(
        self,
        template1_name: str,
        template2_name: str,
        features1: Set[str],
        features2: Set[str]
    ) -> Group:
        """Renderiza comparación entre dos templates"""
        # Calcular conjuntos
        common = sorted(features1 & features2)
        only_template1 = sorted(features1 - features2)
        only_template2 = sorted(features2 - features1)
        
        # Calcular similitud
        total_unique = len(features1 | features2)
        similarity = (len(common) / total_unique * 100) if total_unique > 0 else 0
        
        # Título
        title_text = Text()
        title_text.append("Comparación de Templates\n\n", style="bold white")
        title_text.append(f"A: ", style="dim white")
        title_text.append(f"{template1_name}\n", style="cyan")
        title_text.append(f"B: ", style="dim white")
        title_text.append(f"{template2_name}", style="white")
        
        title_panel = Panel(
            Align.center(title_text),
            style="blue",
            border_style="cyan",
            box=box.ROUNDED
        )
        
        # Tabla de comparación
        table = Table(
            box=box.ROUNDED,
            expand=True,
            show_header=True,
            border_style="blue",
            show_lines=True
        )
        
        table.add_column("COMUNES", style="white", no_wrap=False, header_style="bold cyan", width=30)
        table.add_column(f"DIFFS A", style="cyan", no_wrap=False, header_style="bold cyan", width=35)
        table.add_column(f"DIFFS B", style="white", no_wrap=False, header_style="bold cyan", width=35)
        
        # Construir listas de diffs con signos
        diffs_a = [(f"+ {f}", "cyan") if f in only_template1 else (f"- {f}", "dim white")
                   for f in sorted(only_template1)] + \
                  [(f"- {f}", "dim white") for f in sorted(features2 - features1) if f not in only_template1]
        
        diffs_b = [(f"+ {f}", "white") if f in only_template2 else (f"- {f}", "dim white")
                   for f in sorted(only_template2)] + \
                  [(f"- {f}", "dim white") for f in sorted(features1 - features2) if f not in only_template2]
        
        max_rows = max(len(common), len(diffs_a), len(diffs_b))
        
        for i in range(max_rows):
            col1 = common[i] if i < len(common) else ""
            
            col2 = ""
            col2_style = ""
            if i < len(diffs_a):
                col2, col2_style = diffs_a[i]
            
            col3 = ""
            col3_style = ""
            if i < len(diffs_b):
                col3, col3_style = diffs_b[i]
            
            col2_text = Text(col2, style=col2_style) if col2 else ""
            col3_text = Text(col3, style=col3_style) if col3 else ""
            
            table.add_row(col1, col2_text, col3_text)
        
        # Estadísticas
        stats_text = Text()
        stats_text.append("Análisis de Similitud\n\n", style="bold white")
        stats_text.append(f"Similitud: {similarity:.1f}%\n\n", style="cyan")
        stats_text.append(f"Comunes: {len(common)} ({len(common)/total_unique*100:.1f}%)\n", style="white")
        stats_text.append(f"Extras A: {len(only_template1)} ({len(only_template1)/len(features1)*100:.1f}%)\n", style="cyan")
        stats_text.append(f"Extras B: {len(only_template2)} ({len(only_template2)/len(features2)*100:.1f}%)\n", style="white")
        stats_text.append(f"\nTotal Features Únicos: {total_unique}", style="bold white")
        
        stats_panel = Panel(
            Align.center(stats_text),
            style="blue",
            border_style="cyan",
            box=box.ROUNDED,
            title="Estadísticas",
            title_style="bold white"
        )
        
        return Group(title_panel, Text(""), table, Text(""), stats_panel)
    
    def _create_stats_panel(self, common, only_template, missing):
        """Crea panel de estadísticas"""
        total = len(common) + len(only_template)
        baseline_total = len(common) + len(missing)
        
        compliance = (len(common) / baseline_total * 100) if baseline_total > 0 else 0
        
        # Determinar estado
        if compliance >= 90:
            color = "green"
            status = "EXCELENTE"
        elif compliance >= 75:
            color = "yellow"
            status = "BUENO"
        elif compliance >= 50:
            color = "yellow"
            status = "ACEPTABLE"
        else:
            color = "red"
            status = "CRÍTICO"
        
        stats_text = Text()
        stats_text.append("Estadísticas\n\n", style="bold white")
        stats_text.append(f"Compliance: ", style="dim white")
        stats_text.append(f"{compliance:.1f}% ", style=f"bold {color}")
        stats_text.append(f"[{status}]\n\n", style=f"{color}")
        stats_text.append(f"Comunes: {len(common)}  ", style="green")
        stats_text.append(f"Extras: {len(only_template)}  ", style="yellow")
        stats_text.append(f"Faltantes: {len(missing)}", style="red")
        
        return Panel(
            Align.center(stats_text),
            style="dim",
            border_style=color,
            box=box.ROUNDED
        )
    
    def render_outliers_table(
        self,
        analysis: CohortAnalysis,
        top_n: int = 10
    ) -> Group:
        """Renderiza tabla de templates con más desviaciones"""
        outliers = analysis.calculate_outliers()[:top_n]
        
        if not outliers:
            return Panel(
                Align.center(Text("No hay outliers detectados", style="bold green")),
                title="Outliers",
                title_style="bold green",
                style="dim",
                border_style="green",
                box=box.ROUNDED
            )
        
        title = f"Top Outliers - {analysis.label}"
        
        table = Table(
            box=box.ROUNDED,
            expand=True,
            show_header=True,
            header_style="bold cyan",
            border_style="red",
            title=title,
            title_style="bold red",
            show_lines=True
        )
        
        table.add_column("#", justify="right", style="white", width=5)
        table.add_column("Device Template", style="white", no_wrap=False)
        table.add_column("Desviaciones", justify="center", style="red", width=14)
        table.add_column("Severidad", justify="center", width=12)
        
        max_dev = max((dev for dev, _ in outliers), default=1)
        
        for rank, (deviation, name) in enumerate(outliers, 1):
            severity_pct = (deviation / max_dev * 100) if max_dev > 0 else 0
            
            if severity_pct >= 80:
                severity_text = "CRÍTICO"
                severity_color = "red"
            elif severity_pct >= 50:
                severity_text = "ALTO"
                severity_color = "yellow"
            elif severity_pct >= 25:
                severity_text = "MEDIO"
                severity_color = "yellow"
            else:
                severity_text = "BAJO"
                severity_color = "green"
            
            table.add_row(
                str(rank),
                name,
                str(deviation),
                Text(severity_text, style=severity_color)
            )
        
        # Resumen
        total_deviations = sum(dev for dev, _ in outliers)
        avg_deviation = total_deviations / len(outliers) if outliers else 0
        
        summary_text = Text()
        summary_text.append(f"Total Templates: ", style="dim white")
        summary_text.append(f"{len(analysis.templates)}\n", style="white")
        summary_text.append(f"Desviación Promedio: ", style="dim white")
        summary_text.append(f"{avg_deviation:.1f}", style="red")
        
        return Group(table, Align.right(Panel(summary_text, style="dim", box=box.ROUNDED, border_style="dim")))
    
    def render_summary_panel(
        self,
        total_devices: int,
        total_templates: int,
        total_cohorts: int,
        baseline_mode: str
    ) -> Group:
        """Renderiza panel de resumen"""
        
        col1 = Panel(
            Align.center(
                Text(str(total_devices), style="bold cyan", justify="center") +
                Text("\nDispositivos", style="dim white")
            ),
            style="dim",
            border_style="cyan",
            box=box.ROUNDED
        )
        
        col2 = Panel(
            Align.center(
                Text(str(total_templates), style="bold white", justify="center") +
                Text("\nTemplates", style="dim white")
            ),
            style="dim",
            border_style="blue",
            box=box.ROUNDED
        )
        
        col3 = Panel(
            Align.center(
                Text(str(total_cohorts), style="bold white", justify="center") +
                Text("\nCohortes", style="dim white")
            ),
            style="dim",
            border_style="blue",
            box=box.ROUNDED
        )
        
        method_panel = Panel(
            Align.center(
                Text("Método de Baseline\n", style="bold white") +
                Text(baseline_mode, style="cyan")
            ),
            style="dim",
            border_style="blue",
            box=box.ROUNDED
        )
        
        title = Panel(
            Align.center(Text("Resumen Ejecutivo del Análisis", style="bold white")),
            style="blue",
            border_style="cyan",
            box=box.ROUNDED
        )
        
        return Group(
            Text(""),
            title,
            Text(""),
            Columns([col1, col2, col3], equal=True, expand=True),
            Text(""),
            method_panel,
            Text("")
        )
    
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
        
        title_panel = Panel(
            Align.center(title_text),
            style="blue",
            border_style="cyan",
            box=box.ROUNDED
        )
        
        # Obtener parámetros
        parameters = config_input.get("parameters", {})
        
        if not parameters:
            return Group(
                title_panel,
                Panel(
                    Align.center(Text("No se pudieron obtener los parámetros de configuración", style="yellow")),
                    style="dim",
                    border_style="yellow"
                )
            )
        
        # Tabla de parámetros de configuración
        params_table = Table(
            title="Parámetros de Configuración (Valores Reales)",
            title_style="bold cyan",
            box=box.ROUNDED,
            show_header=True,
            header_style="bold cyan",
            border_style="blue",
            expand=True,
            show_lines=True
        )
        
        params_table.add_column("Parámetro", style="white", no_wrap=False, width=40)
        params_table.add_column("Valor", style="cyan", no_wrap=False, width=50)
        params_table.add_column("Tipo", style="dim white", justify="center", width=10)
        
        # Ordenar parámetros
        sorted_params = sorted(parameters.items())
        
        for param_name, param_value in sorted_params:
            # Formatear valor
            if isinstance(param_value, (dict, list)):
                value_str = json.dumps(param_value, indent=2)
                value_display = Text(value_str[:100] + "..." if len(value_str) > 100 else value_str, style="cyan")
            elif param_value is None:
                value_display = Text("(vacío)", style="dim")
            else:
                value_str = str(param_value)
                value_display = Text(value_str, style="cyan")
            
            # Determinar tipo
            param_type = type(param_value).__name__
            
            params_table.add_row(
                param_name,
                value_display,
                param_type
            )
        
        # Tabla de Feature Templates
        features_table = Table(
            title="Feature Templates Aplicados",
            title_style="bold white",
            box=box.ROUNDED,
            show_header=True,
            header_style="bold cyan",
            border_style="blue",
            expand=True
        )
        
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
        
        title_panel = Panel(
            Align.center(title_text),
            style="blue",
            border_style="cyan",
            box=box.ROUNDED
        )
        
        # Obtener parámetros de ambos dispositivos
        params1 = config1.get("parameters", {})
        params2 = config2.get("parameters", {})
        
        if not params1 and not params2:
            return Group(
                title_panel,
                Panel(
                    Align.center(Text("No se pudieron obtener los parámetros de configuración", style="yellow")),
                    style="dim",
                    border_style="yellow"
                )
            )
        
        # Encontrar diferencias en parámetros
        all_params = set(params1.keys()) | set(params2.keys())
        common_params = set(params1.keys()) & set(params2.keys())
        only_device1 = set(params1.keys()) - set(params2.keys())
        only_device2 = set(params2.keys()) - set(params1.keys())
        
        # Parámetros con valores diferentes
        different_values = []
        for param in common_params:
            val1 = params1[param]
            val2 = params2[param]
            if val1 != val2:
                different_values.append(param)
        
        # Tabla de diferencias
        if different_values or only_device1 or only_device2:
            diff_table = Table(
                title="Diferencias en Parámetros",
                title_style="bold yellow",
                box=box.ROUNDED,
                show_header=True,
                header_style="bold white",
                border_style="yellow",
                expand=True,
                show_lines=True
            )
            
            diff_table.add_column("Parámetro", style="white", no_wrap=False, width=30)
            diff_table.add_column(f"Valor A\n{device1.hostname}", style="cyan", no_wrap=False, width=35)
            diff_table.add_column(f"Valor B\n{device2.hostname}", style="white", no_wrap=False, width=35)
            diff_table.add_column("Estado", justify="center", style="yellow", width=12)
            
            # Parámetros con valores diferentes
            for param in sorted(different_values):
                val1 = params1[param]
                val2 = params2[param]
                
                # Formatear valores para display
                val1_str = json.dumps(val1) if isinstance(val1, (dict, list)) else str(val1)
                val2_str = json.dumps(val2) if isinstance(val2, (dict, list)) else str(val2)
                
                # Truncar si es muy largo
                if len(val1_str) > 50:
                    val1_str = val1_str[:47] + "..."
                if len(val2_str) > 50:
                    val2_str = val2_str[:47] + "..."
                
                diff_table.add_row(
                    param,
                    val1_str,
                    val2_str,
                    Text("DIFERENTE", style="bold yellow")
                )
            
            # Parámetros solo en device1
            for param in sorted(only_device1):
                val1 = params1[param]
                val1_str = json.dumps(val1) if isinstance(val1, (dict, list)) else str(val1)
                if len(val1_str) > 50:
                    val1_str = val1_str[:47] + "..."
                
                diff_table.add_row(
                    param,
                    val1_str,
                    Text("(ausente)", style="dim"),
                    Text("SOLO A", style="cyan")
                )
            
            # Parámetros solo en device2
            for param in sorted(only_device2):
                val2 = params2[param]
                val2_str = json.dumps(val2) if isinstance(val2, (dict, list)) else str(val2)
                if len(val2_str) > 50:
                    val2_str = val2_str[:47] + "..."
                
                diff_table.add_row(
                    param,
                    Text("(ausente)", style="dim"),
                    val2_str,
                    Text("SOLO B", style="white")
                )
        else:
            diff_table = None
        
        # Tabla de parámetros comunes e iguales (muestra resumida)
        same_params = [p for p in common_params if p not in different_values]
        same_table = None
        
        if same_params:
            same_table = Table(
                title=f"Parámetros Comunes Idénticos ({len(same_params)} total)",
                title_style="bold green",
                box=box.ROUNDED,
                show_header=True,
                header_style="bold white",
                border_style="green",
                expand=True
            )
            
            same_table.add_column("#", justify="right", style="dim white", width=5)
            same_table.add_column("Parámetro", style="white", no_wrap=False, width=35)
            same_table.add_column("Valor", style="green", no_wrap=False, width=50)
            
            # Mostrar solo los primeros 20 para no saturar
            for idx, param in enumerate(sorted(same_params)[:20], 1):
                val = params1[param]
                val_str = json.dumps(val) if isinstance(val, (dict, list)) else str(val)
                if len(val_str) > 60:
                    val_str = val_str[:57] + "..."
                
                same_table.add_row(str(idx), param, val_str)
            
            if len(same_params) > 20:
                same_table.caption = f"(Mostrando 20 de {len(same_params)})"
        
        # Estadísticas
        total_params = len(all_params)
        total_diffs = len(different_values) + len(only_device1) + len(only_device2)
        similarity = ((total_params - total_diffs) / total_params * 100) if total_params > 0 else 0
        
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
        
        stats_panel = Panel(
            Align.center(stats_text),
            style="blue",
            border_style="cyan",
            box=box.ROUNDED,
            title="Estadísticas",
            title_style="bold white"
        )
        
        # Construir resultado
        result_parts = [title_panel, Text("")]
        
        if diff_table:
            result_parts.append(diff_table)
            result_parts.append(Text(""))
        else:
            result_parts.append(
                Panel(
                    Align.center(Text("No se encontraron diferencias\nAmbos dispositivos tienen parámetros idénticos", style="bold green")),
                    style="dim",
                    border_style="green",
                    box=box.ROUNDED
                )
            )
            result_parts.append(Text(""))
        
        if same_table:
            result_parts.append(same_table)
            result_parts.append(Text(""))
        
        result_parts.append(stats_panel)
        
        return Group(*result_parts)


# ==================== EXPORTACIÓN ====================

class DataExporter:
    """Manejador de exportación de datos"""
    
    @staticmethod
    def export_json(
        analysis_results: Dict[str, CohortAnalysis],
        devices: List[Device],
        template_map: Dict[str, DeviceTemplate],
        output_path: str
    ):
        """Exporta resultados a JSON"""
        logger.info(f"Exportando a JSON: {output_path}")
        
        export_data = {
            "metadata": {
                "version": "2.1.0",
                "total_devices": len(devices),
                "total_templates": len(template_map),
                "total_cohorts": len(analysis_results)
            },
            "devices": [
                {
                    "hostname": d.hostname,
                    "system_ip": d.system_ip,
                    "uuid": d.uuid,
                    "site_id": d.site_id,
                    "reachability": d.reachability
                }
                for d in devices
            ],
            "templates": {
                tid: {
                    "name": tmpl.name,
                    "device_type": tmpl.device_type,
                    "features": [name for name, _ in tmpl.feature_templates]
                }
                for tid, tmpl in template_map.items()
            },
            "cohorts": {}
        }
        
        for label, analysis in analysis_results.items():
            export_data["cohorts"][label] = {
                "baseline_method": analysis.baseline_method,
                "baseline": sorted(list(analysis.baseline)),
                "templates": {
                    tmpl.name: sorted(list(analysis.feature_sets[tid]))
                    for tid, tmpl in analysis.templates.items()
                },
                "outliers": [
                    {"template": name, "deviations": dev}
                    for dev, name in analysis.calculate_outliers()
                ]
            }
        
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(export_data, f, indent=2, ensure_ascii=False)
        
        logger.info(f"JSON exportado: {output_path}")
    
    @staticmethod
    def export_csv(
        analysis_results: Dict[str, CohortAnalysis],
        template_map: Dict[str, DeviceTemplate],
        output_path: str
    ):
        """Exporta resultados a CSV"""
        logger.info(f"Exportando a CSV: {output_path}")
        
        with open(output_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow([
                "cohort",
                "device_template",
                "device_type",
                "feature_name",
                "feature_type",
                "in_baseline"
            ])
            
            for label, analysis in analysis_results.items():
                for tid, tmpl in analysis.templates.items():
                    for feature_name, feature_type in tmpl.feature_templates:
                        in_baseline = "Yes" if feature_name in analysis.baseline else "No"
                        writer.writerow([
                            label,
                            tmpl.name,
                            tmpl.device_type,
                            feature_name,
                            feature_type,
                            in_baseline
                        ])
        
        logger.info(f"CSV exportado: {output_path}")


# ==================== ORQUESTADOR PRINCIPAL ====================

class SDWANAuditOrchestrator:
    """Orquestador principal del proceso de auditoría"""
    
    def __init__(self, api: Rest):
        self.client = VManageClient(api)
        self.analyzer = TemplateAnalyzer(self.client)
        self.ui = UIRenderer(self.analyzer)
        self.exporter = DataExporter()
    
    def run_analysis(
        self,
        include_controllers: bool = False,
        template_regex: Optional[str] = None,
        device_regex: Optional[str] = None,
        baseline_mode: str = "majority",
        baseline_threshold: float = 0.80,
        cohort_mode: str = "deviceType",
        cohort_regex: Optional[str] = None,
        include_unreachable: bool = False
    ) -> Dict[str, Any]:
        """
        Ejecuta el análisis completo
        
        Returns:
            Diccionario con todos los resultados del análisis
        """
        logger.info("=" * 60)
        logger.info("Iniciando análisis SD-WAN")
        logger.info("=" * 60)
        
        # 1. Obtener dispositivos
        all_devices = self.client.fetch_devices()
        if not all_devices:
            raise ValueError("No hay dispositivos en el inventario")
        
        # 2. Filtrar dispositivos
        filtered_devices = self._filter_devices(
            all_devices,
            device_regex,
            include_unreachable
        )
        if not filtered_devices:
            raise ValueError("No hay dispositivos que cumplan los criterios de filtrado")
        
        # 3. Obtener Device Templates
        all_templates = self.client.fetch_device_templates()
        if not all_templates:
            raise ValueError("No hay Device Templates en vManage")
        
        # 4. Filtrar templates por regex
        filtered_template_ids = self._filter_templates(all_templates, template_regex)
        if not filtered_template_ids:
            raise ValueError("El filtro no coincide con ningún Device Template")
        
        # 5. Construir mapa de Device Templates con Feature Templates
        template_map = self.analyzer.build_device_template_map(
            filtered_template_ids,
            include_controllers
        )
        if not template_map:
            raise ValueError("No hay Device Templates válidos después del filtrado")
        
        # 6. Mapear dispositivos a templates
        device_to_template = self._build_device_template_mapping(
            template_map.keys(),
            filtered_devices
        )
        
        # Filtrar dispositivos que no tienen template asignado
        final_devices = [d for d in filtered_devices if d.uuid in device_to_template]
        if not final_devices:
            raise ValueError("Ningún dispositivo tiene Device Template asignado")
        
        # Actualizar lista de templates usados
        used_template_ids = set(device_to_template.values())
        template_map = {tid: tmpl for tid, tmpl in template_map.items() if tid in used_template_ids}
        
        # 7. Crear cohortes
        cohorts = self.analyzer.create_cohorts(
            template_map.keys(),
            template_map,
            mode=cohort_mode,
            regex_pattern=cohort_regex
        )
        
        # 8. Analizar cada cohorte
        analysis_results = self.analyzer.analyze_cohorts(
            cohorts,
            template_map,
            baseline_mode,
            baseline_threshold
        )
        
        logger.info("=" * 60)
        logger.info("Análisis completado exitosamente")
        logger.info("=" * 60)
        
        return {
            "devices": final_devices,
            "device_to_template": device_to_template,
            "template_map": template_map,
            "cohorts": analysis_results
        }
    
    def _filter_devices(
        self,
        devices: List[Device],
        hostname_regex: Optional[str],
        include_unreachable: bool
    ) -> List[Device]:
        """Filtra dispositivos por reachability y hostname"""
        filtered = []
        pattern = re.compile(hostname_regex) if hostname_regex else None
        
        for device in devices:
            # Filtro de reachability
            if not include_unreachable and not device.is_reachable():
                continue
            
            # Filtro de hostname
            if pattern and device.hostname and not pattern.search(device.hostname):
                continue
            
            filtered.append(device)
        
        logger.info(f"Dispositivos después de filtrado: {len(filtered)}/{len(devices)}")
        return filtered
    
    def _filter_templates(
        self,
        templates: List[Dict[str, Any]],
        template_regex: Optional[str]
    ) -> Set[str]:
        """Filtra templates por nombre usando regex"""
        pattern = re.compile(template_regex) if template_regex else None
        filtered_ids = set()
        
        for tmpl in templates:
            name = tmpl.get("templateName") or ""
            if pattern and not pattern.search(name):
                continue
            
            template_id = tmpl.get("templateId")
            if template_id:
                filtered_ids.add(template_id)
        
        logger.info(f"Templates después de filtrado: {len(filtered_ids)}/{len(templates)}")
        return filtered_ids
    
    def _build_device_template_mapping(
        self,
        template_ids: Iterable[str],
        devices: List[Device]
    ) -> Dict[str, str]:
        """Construye mapeo de dispositivo UUID -> template ID"""
        device_to_template = {}
        
        for tid in template_ids:
            attachments = self.client.fetch_template_attachments(tid)
            for attachment in attachments:
                uuid = attachment.get("uuid") or attachment.get("chassisNumber")
                if uuid:
                    device_to_template[uuid] = tid
        
        logger.info(f"Dispositivos con template asignado: {len(device_to_template)}")
        return device_to_template


# ==================== MODOS DE EJECUCIÓN ====================

def run_interactive_mode():
    """Modo interactivo con TUI"""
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
            _display_interactive_results(orchestrator, results)
            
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
                console.print(Panel(
                    Align.center(success_text),
                    style="dim",
                    border_style="green",
                    box=box.ROUNDED,
                    title="Archivos Generados",
                    title_style="bold green"
                ))
            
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


def _display_interactive_results(orchestrator: SDWANAuditOrchestrator, results: Dict[str, Any]):
    """Muestra los resultados en modo interactivo"""
    devices = results["devices"]
    device_to_template = results["device_to_template"]
    template_map = results["template_map"]
    cohorts = results["cohorts"]
    
    # Resumen general
    console.print("\n")
    console.print(orchestrator.ui.render_summary_panel(
        total_devices=len(devices),
        total_templates=len(template_map),
        total_cohorts=len(cohorts),
        baseline_mode=list(cohorts.values())[0].baseline_method if cohorts else "N/A"
    ))
    
    # Tabla de dispositivos
    console.print("\n")
    console.print(orchestrator.ui.render_devices_table(
        devices,
        device_to_template,
        template_map
    ))
    
    # Por cada cohorte
    for idx, (label, analysis) in enumerate(cohorts.items(), 1):
        console.print("\n")
        console.print(Rule(style="blue"))
        
        cohort_title = Text()
        cohort_title.append(f"COHORTE {idx}/{len(cohorts)}: ", style="bold cyan")
        cohort_title.append(label, style="bold white")
        
        cohort_info = Text()
        cohort_info.append(f"Templates: ", style="dim")
        cohort_info.append(f"{len(analysis.templates)}", style="white")
        cohort_info.append(f"  |  Baseline: ", style="dim")
        cohort_info.append(f"{len(analysis.baseline)}", style="white")
        cohort_info.append(f"  |  Método: ", style="dim")
        cohort_info.append(f"{analysis.baseline_method}", style="white")
        
        console.print(Panel(
            Group(
                Align.center(cohort_title),
                Text(""),
                Align.center(cohort_info)
            ),
            style="blue",
            border_style="cyan",
            box=box.ROUNDED,
            expand=True
        ))
        console.print("")
        
        # Baseline
        console.print(orchestrator.ui.render_baseline_table(
            analysis.baseline,
            analysis.baseline_method,
            label
        ))
        
        # Outliers
        console.print(orchestrator.ui.render_outliers_table(analysis))
        
        # Navegación por templates
        template_names = sorted([tmpl.name for tmpl in analysis.templates.values()])
        last_choice = None
        
        while True:
            choices = template_names + [
                "[Comparar 2 Templates]",
                "[Ver Configuración de Dispositivo]",
                "[Comparar Configuración de 2 Dispositivos]",
                "[Siguiente cohorte]"
            ]
            default = last_choice if last_choice in choices else choices[0]
            
            choice = questionary.select(
                f"\nNavegar Device Templates de '{label}' (o continuar):",
                choices=choices,
                default=default
            ).ask()
            
            if not choice or choice == "[Siguiente cohorte]":
                break
            
            # Opción de ver configuración de dispositivo
            if choice == "[Ver Configuración de Dispositivo]":
                # Obtener lista de dispositivos para este template
                device_choices = []
                for device in devices:
                    template_id = device_to_template.get(device.uuid)
                    if template_id and template_id in analysis.templates:
                        device_choices.append(f"{device.hostname} ({device.system_ip})")
                
                if not device_choices:
                    console.print("[yellow]No hay dispositivos disponibles[/yellow]")
                    continue
                
                device_choice = questionary.select(
                    "Selecciona un dispositivo:",
                    choices=device_choices + ["[Volver]"]
                ).ask()
                
                if not device_choice or device_choice == "[Volver]":
                    continue
                
                # Encontrar el dispositivo seleccionado
                selected_device = None
                for device in devices:
                    if f"{device.hostname} ({device.system_ip})" == device_choice:
                        selected_device = device
                        break
                
                if selected_device:
                    template_id = device_to_template.get(selected_device.uuid)
                    template = template_map.get(template_id)
                    
                    if template:
                        # OBTENER VALORES REALES DE CONFIGURACIÓN
                        config_input = orchestrator.client.fetch_device_config_input(
                            template_id,
                            selected_device.uuid
                        )
                        
                        console.print("\n")
                        console.print(orchestrator.ui.render_device_config_with_values(
                            selected_device,
                            template,
                            config_input
                        ))
                
                continue
            
            # Opción de comparar configuración de 2 dispositivos
            if choice == "[Comparar Configuración de 2 Dispositivos]":
                # Obtener lista de dispositivos
                device_choices = []
                for device in devices:
                    template_id = device_to_template.get(device.uuid)
                    if template_id and template_id in analysis.templates:
                        device_choices.append(f"{device.hostname} ({device.system_ip})")
                
                if len(device_choices) < 2:
                    console.print("[yellow]Se necesitan al menos 2 dispositivos para comparar[/yellow]")
                    continue
                
                console.print("\n")
                console.print(Panel(
                    Align.center(Text("COMPARACIÓN DE CONFIGURACIÓN", style="bold white")),
                    style="blue",
                    border_style="cyan",
                    box=box.ROUNDED
                ))
                
                device1_choice = questionary.select(
                    "Selecciona el PRIMER dispositivo (A):",
                    choices=device_choices
                ).ask()
                
                if not device1_choice:
                    continue
                
                available_devices = [d for d in device_choices if d != device1_choice]
                device2_choice = questionary.select(
                    "Selecciona el SEGUNDO dispositivo (B):",
                    choices=available_devices
                ).ask()
                
                if not device2_choice:
                    continue
                
                # Encontrar los dispositivos seleccionados
                device1 = None
                device2 = None
                for device in devices:
                    device_str = f"{device.hostname} ({device.system_ip})"
                    if device_str == device1_choice:
                        device1 = device
                    elif device_str == device2_choice:
                        device2 = device
                
                if device1 and device2:
                    template_id1 = device_to_template.get(device1.uuid)
                    template_id2 = device_to_template.get(device2.uuid)
                    
                    template1 = template_map.get(template_id1)
                    template2 = template_map.get(template_id2)
                    
                    if template1 and template2:
                        # OBTENER VALORES REALES DE AMBOS DISPOSITIVOS
                        config1 = orchestrator.client.fetch_device_config_input(
                            template_id1,
                            device1.uuid
                        )
                        config2 = orchestrator.client.fetch_device_config_input(
                            template_id2,
                            device2.uuid
                        )
                        
                        console.print("\n")
                        console.print(orchestrator.ui.render_config_comparison_with_values(
                            device1,
                            device2,
                            template1,
                            template2,
                            config1,
                            config2
                        ))
                
                continue
            
            # Opción de comparar 2 templates
            if choice == "[Comparar 2 Templates]":
                if len(template_names) < 2:
                    console.print("[yellow]Se necesitan al menos 2 templates para comparar[/yellow]")
                    continue
                
                console.print("\n")
                console.print(Panel(
                    Align.center(Text("MODO COMPARACIÓN", style="bold white")),
                    style="blue",
                    border_style="cyan",
                    box=box.ROUNDED
                ))
                
                template1_name = questionary.select(
                    "Selecciona el PRIMER template (A):",
                    choices=template_names
                ).ask()
                
                if not template1_name:
                    continue
                
                available_templates = [t for t in template_names if t != template1_name]
                template2_name = questionary.select(
                    "Selecciona el SEGUNDO template (B):",
                    choices=available_templates
                ).ask()
                
                if not template2_name:
                    continue
                
                template1_id = next(
                    (tid for tid, tmpl in analysis.templates.items() if tmpl.name == template1_name),
                    None
                )
                template2_id = next(
                    (tid for tid, tmpl in analysis.templates.items() if tmpl.name == template2_name),
                    None
                )
                
                if template1_id and template2_id:
                    console.print("\n")
                    console.print(orchestrator.ui.render_comparison_table(
                        template1_name,
                        template2_name,
                        analysis.feature_sets[template1_id],
                        analysis.feature_sets[template2_id]
                    ))
                
                continue
            
            last_choice = choice
            
            template_id = next(
                (tid for tid, tmpl in analysis.templates.items() if tmpl.name == choice),
                None
            )
            
            if template_id:
                console.print("\n")
                console.print(orchestrator.ui.render_diff_table(
                    choice,
                    analysis.feature_sets[template_id],
                    analysis.baseline
                ))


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


# ==================== MAIN ====================

def main():
    """Punto de entrada principal"""
    parser = argparse.ArgumentParser(
        description="SD-WAN Configuration Audit Manager - Análisis con Valores Reales de Parámetros",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Ejemplos de uso:

  Modo interactivo (recomendado):
    python sdwan_audit_manager_with_values.py

  Modo no-interactivo con configuración por defecto:
    python sdwan_audit_manager_with_values.py --non-interactive

  Análisis personalizado con exportación:
    python sdwan_audit_manager_with_values.py --non-interactive \\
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