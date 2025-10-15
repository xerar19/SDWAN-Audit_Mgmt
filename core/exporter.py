import json
import csv
from typing import Dict, Any

from src.models.cohort import CohortAnalysis
from src.models.device_template import DeviceTemplate
from src.models.device import Device
from src.config.settings import logger

class DataExporter:
    @staticmethod
    def export_json(analysis_results: Dict[str, CohortAnalysis], devices, template_map, output_path: str):
        data = {
            "metadata": {
                "version": "2.1.0",
                "total_devices": len(devices),
                "total_templates": len(template_map),
                "total_cohorts": len(analysis_results)
            },
            "devices": [d.__dict__ for d in devices],
            "templates": {
                tid: {
                    "name": tmpl.name,
                    "device_type": tmpl.device_type,
                    "features": [n for n, _ in tmpl.feature_templates]
                } for tid, tmpl in template_map.items()
            },
            "cohorts": {}
        }
        for label, analysis in analysis_results.items():
            data["cohorts"][label] = {
                "baseline_method": analysis.baseline_method,
                "baseline": sorted(list(analysis.baseline)),
                "templates": {
                    tmpl.name: sorted(list(analysis.feature_sets[tid]))
                    for tid, tmpl in analysis.templates.items()
                },
                "outliers": [{"template": name, "deviations": dev}
                             for dev, name in analysis.calculate_outliers()]
            }
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        logger.info(f"Exportado JSON: {output_path}")

    @staticmethod
    def export_csv(analysis_results, template_map, output_path):
        with open(output_path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["cohort", "device_template", "device_type", "feature_name", "feature_type", "in_baseline"])
            for label, analysis in analysis_results.items():
                for tid, tmpl in analysis.templates.items():
                    for fname, ftype in tmpl.feature_templates:
                        inb = "Yes" if fname in analysis.baseline else "No"
                        w.writerow([label, tmpl.name, tmpl.device_type, fname, ftype, inb])
        logger.info(f"Exportado CSV: {output_path}")