import re
from typing import Dict, List, Any, Optional, Iterable, Set

from src.core.client import VManageClient
from src.core.analyzer import TemplateAnalyzer
from src.core.exporter import DataExporter
from src.models.device import Device
from src.config.settings import logger

class SDWANAuditOrchestrator:
    """Orquestador principal del proceso de auditoría"""
    
    def __init__(self, api):
        self.client = VManageClient(api)
        self.analyzer = TemplateAnalyzer(self.client)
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
