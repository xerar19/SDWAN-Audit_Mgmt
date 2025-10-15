import json
import csv
from typing import Dict, List

from src.models.cohort import CohortAnalysis
from src.models.device import Device
from src.models.device_template import DeviceTemplate
from src.config.settings import logger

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
