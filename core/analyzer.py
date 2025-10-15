import re
import math
from collections import Counter, defaultdict
from typing import Dict, Set, Iterable, Optional, Tuple

from src.models.device_template import DeviceTemplate
from src.models.cohort import CohortAnalysis
from src.config.settings import CONFIG, logger

class TemplateAnalyzer:
    def __init__(self, client):
        self.client = client
        self.suspicious_pattern = re.compile(CONFIG.SUSPICIOUS_NAME_PATTERN, re.IGNORECASE)

    def build_device_template_map(self, template_ids: Set[str], include_controllers=False) -> Dict[str, DeviceTemplate]:
        feature_index = self.client.get_feature_index()
        template_map = {}
        for tid in template_ids:
            try:
                obj = self.client.fetch_template_object(tid)
                name = obj.get("templateName", "")
                device_type = (obj.get("deviceType") or "").lower()
                if not include_controllers and device_type in CONFIG.CONTROLLER_TYPES:
                    continue
                features = []
                for gen in obj.get("generalTemplates", []) or []:
                    fid = gen.get("templateId") or gen.get("id")
                    fname = gen.get("templateName") or gen.get("name")
                    ftype = gen.get("templateType") or ""
                    if (not fname or fname == fid) and fid in feature_index:
                        fname, resolved_type = feature_index[fid]
                        if not ftype:
                            ftype = resolved_type
                    features.append((fname or fid or "UNKNOWN", ftype))
                template_map[tid] = DeviceTemplate(tid, name, device_type, features)
            except Exception as e:
                logger.warning(f"Error procesando template {tid}: {e}")
        return template_map

    def calculate_baseline(self, feature_sets: Dict[str, Set[str]], mode="majority", threshold=0.8) -> Tuple[Set[str], str]:
        if not feature_sets:
            return set(), "vacío"
        if mode == "intersection":
            baseline = set.intersection(*feature_sets.values())
            return baseline, "intersección exacta"
        counter = Counter()
        for s in feature_sets.values():
            counter.update(s)
        min_occ = max(1, int(math.ceil(threshold * len(feature_sets) - 1e-9)))
        baseline = {f for f, c in counter.items() if c >= min_occ}
        return baseline, f"mayoría ≥ {int(threshold*100)}%"

    def create_cohorts(self, template_ids, template_map, mode="deviceType", regex_pattern=None):
        cohorts = defaultdict(list)
        if mode == "none":
            cohorts["all"] = list(template_ids)
            return dict(cohorts)
        if mode == "deviceType":
            for tid in template_ids:
                t = template_map[tid]
                cohorts[t.device_type or "unknown"].append(tid)
        elif mode == "regex":
            try:
                pattern = re.compile(regex_pattern)
                for tid in template_ids:
                    name = template_map[tid].name
                    match = pattern.search(name or "")
                    label = match.group(1) if match and match.groups() else (match.group(0) if match else "no-match")
                    cohorts[label].append(tid)
            except re.error:
                cohorts["all"] = list(template_ids)
        return dict(cohorts)

    def analyze_cohorts(self, cohorts, template_map, baseline_mode="majority", baseline_threshold=0.8):
        results = {}
        for label, tids in cohorts.items():
            feature_sets = {tid: template_map[tid].get_feature_names() for tid in tids}
            baseline, method = self.calculate_baseline(feature_sets, baseline_mode, baseline_threshold)
            results[label] = CohortAnalysis(label, baseline, method, {tid: template_map[tid] for tid in tids}, feature_sets)
        return results

    def is_suspicious_feature(self, feature_name: str) -> bool:
        return bool(self.suspicious_pattern.search(feature_name))