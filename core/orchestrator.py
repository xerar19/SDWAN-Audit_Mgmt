import re
from typing import Dict, List, Any, Optional, Iterable, Set
from rich.console import Console

from src.core.client import VManageClient
from src.core.analyzer import TemplateAnalyzer
from src.core.exporter import DataExporter
from src.models.device import Device
from src.config.settings import logger

console = Console()

class SDWANAuditOrchestrator:
    def __init__(self, api):
        self.client = VManageClient(api)
        self.analyzer = TemplateAnalyzer(self.client)
        self.exporter = DataExporter()

    def run_analysis(self, include_controllers=False, template_regex=None,
                     device_regex=None, baseline_mode="majority", baseline_threshold=0.8,
                     cohort_mode="deviceType", cohort_regex=None, include_unreachable=False):
        logger.info("Iniciando análisis SD-WAN")
        all_devices = self.client.fetch_devices()
        devices = self._filter_devices(all_devices, device_regex, include_unreachable)
        templates = self.client.fetch_device_templates()
        filtered_ids = self._filter_templates(templates, template_regex)
        template_map = self.analyzer.build_device_template_map(filtered_ids, include_controllers)
        device_to_template = self._build_device_template_mapping(template_map.keys(), devices)
        final_devices = [d for d in devices if d["uuid"] in device_to_template]
        used_templates = {tid: tmpl for tid, tmpl in template_map.items() if tid in device_to_template.values()}
        cohorts = self.analyzer.create_cohorts(used_templates.keys(), used_templates, cohort_mode, cohort_regex)
        results = self.analyzer.analyze_cohorts(cohorts, used_templates, baseline_mode, baseline_threshold)
        return {"devices": final_devices, "device_to_template": device_to_template,
                "template_map": used_templates, "cohorts": results}

    def _filter_devices(self, devices: List[Dict[str, Any]], hostname_regex: Optional[str], include_unreachable: bool):
        pattern = re.compile(hostname_regex) if hostname_regex else None
        filtered = []
        for d in devices:
            if not include_unreachable and d.get("reachability") != "reachable":
                continue
            if pattern and not pattern.search(d.get("host-name", "")):
                continue
            filtered.append(d)
        logger.info(f"Dispositivos después de filtrado: {len(filtered)}/{len(devices)}")
        return filtered

    def _filter_templates(self, templates, template_regex):
        pattern = re.compile(template_regex) if template_regex else None
        ids = set()
        for t in templates:
            name = t.get("templateName") or ""
            if pattern and not pattern.search(name):
                continue
            if tid := t.get("templateId"):
                ids.add(tid)
        return ids

    def _build_device_template_mapping(self, template_ids: Iterable[str], devices: List[Dict[str, Any]]):
        mapping = {}
        for tid in template_ids:
            for att in self.client.fetch_template_attachments(tid):
                uuid = att.get("uuid") or att.get("chassisNumber")
                if uuid:
                    mapping[uuid] = tid
        return mapping