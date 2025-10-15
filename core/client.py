import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple

from rich.console import Console
from cisco_sdwan.base.rest_api import Rest, RestAPIException

console = Console()
logger = logging.getLogger("sdwan_audit.client")

class VManageClient:
    """Cliente para interactuar con la API de vManage (Sastre SDK)"""

    def __init__(self, api: Rest):
        self.api = api
        self._feature_index_cache: Optional[Dict[str, Tuple[str, str]]] = None

    def fetch_devices(self) -> List[Dict[str, Any]]:
        """Obtiene el inventario de dispositivos."""
        with console.status("[cyan]Obteniendo inventario de dispositivos...", spinner="dots"):
            try:
                resp = self.api.get("device")
                data = resp.get("data", []) if isinstance(resp, dict) else resp
                console.print(f"[green]✓[/green] {len(data)} dispositivos obtenidos")
                return data
            except RestAPIException as e:
                logger.error(f"Error al obtener dispositivos: {e}")
                raise

    def fetch_device_templates(self) -> List[Dict[str, Any]]:
        """Obtiene todos los Device Templates."""
        with console.status("[cyan]Obteniendo Device Templates...", spinner="dots"):
            try:
                resp = self.api.get("template", "device")
                data = resp.get("data", []) if isinstance(resp, dict) else resp
                console.print(f"[green]✓[/green] {len(data)} Device Templates obtenidos")
                return data
            except RestAPIException as e:
                logger.error(f"Error al obtener Device Templates: {e}")
                raise

    def fetch_template_object(self, template_id: str) -> Dict[str, Any]:
        """Obtiene el objeto completo de un Device Template."""
        try:
            return self.api.get("template", "device", "object", template_id)
        except RestAPIException as e:
            logger.error(f"Error al obtener template {template_id}: {e}")
            raise

    def fetch_template_attachments(self, template_id: str) -> List[Dict[str, Any]]:
        """Obtiene los dispositivos asociados a un Device Template."""
        try:
            resp = self.api.get("template", "device", "config", "attached", template_id)
            return resp.get("data", []) if isinstance(resp, dict) else resp
        except RestAPIException as e:
            logger.warning(f"No se pudieron obtener attachments para template {template_id}: {e}")
            return []

    def get_feature_index(self) -> Dict[str, Tuple[str, str]]:
        """Obtiene índice de Feature Templates."""
        if self._feature_index_cache:
            return self._feature_index_cache
        with console.status("[cyan]Construyendo índice de Feature Templates...", spinner="dots"):
            try:
                resp = self.api.get("template", "feature")
                data = resp.get("data", []) if isinstance(resp, dict) else resp
                index = {
                    (f.get("templateId") or f.get("id")): (
                        f.get("name") or f.get("templateName"),
                        f.get("templateType") or f.get("type") or ""
                    )
                    for f in data if f.get("templateId") or f.get("id")
                }
                self._feature_index_cache = index
                console.print(f"[green]✓[/green] {len(index)} Feature Templates indexados")
                return index
            except RestAPIException as e:
                logger.error(f"Error al obtener Feature Templates: {e}")
                raise

    def fetch_device_config_input(self, template_id: str, device_uuid: str) -> dict:
        """Obtiene los parámetros reales del dispositivo (vManage 20.x+)."""
        try:
            payload = {"templateId": template_id, "deviceIds": [device_uuid]}
            resp = self.api.post(payload, "template/device/config/input")

            # Guardar respuesta cruda
            out_path = Path(f"/tmp/vmanage_input_{device_uuid}_{datetime.now().strftime('%H%M%S')}.json")
            out_path.write_text(json.dumps(resp, indent=2))
            logger.info(f"Respuesta cruda guardada en {out_path}")

            header = resp.get("header", {})
            data_list = resp.get("data", [])
            if not data_list:
                logger.warning(f"No se recibieron parámetros para {device_uuid}")
                return {}

            device_data = data_list[0]
            title_map = {
                col["property"]: col.get("title", col["property"])
                for col in header.get("columns", [])
            }

            params = {
                title_map.get(k, k): v
                for k, v in device_data.items()
                if not k.startswith("csv-")
            }

            return {
                "uuid": device_uuid,
                "template_id": template_id,
                "param_count": len(params),
                "parameters": params,
                "json_file": str(out_path)
            }

        except Exception as e:
            logger.exception(f"Error procesando parámetros desde vManage: {e}")
            return {}