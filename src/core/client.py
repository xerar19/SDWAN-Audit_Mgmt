import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple

from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn, TaskProgressColumn
from cisco_sdwan.base.rest_api import Rest, RestAPIException

from src.models.device import Device

console = Console()
logger = logging.getLogger("sdwan_audit.client")

class VManageClient:
    """Cliente para interactuar con la API de vManage"""
    
    def __init__(self, api: Rest):
        self.api = api
        self._feature_index_cache: Optional[Dict[str, Tuple[str, str]]] = None
    
    def fetch_devices(self) -> List[Device]:
        """Obtiene el inventario completo de dispositivos"""
        with console.status("[cyan]Obteniendo inventario de dispositivos...", spinner="dots"):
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
