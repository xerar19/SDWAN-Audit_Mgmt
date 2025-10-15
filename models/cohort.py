from dataclasses import dataclass
from typing import Dict, Set, List, Tuple
from src.models.device_template import DeviceTemplate

@dataclass
class CohortAnalysis:
    label: str
    baseline: Set[str]
    baseline_method: str
    templates: Dict[str, DeviceTemplate]
    feature_sets: Dict[str, Set[str]]

    def calculate_outliers(self) -> List[Tuple[int, str]]:
        scores = []
        for tid, feature_set in self.feature_sets.items():
            deviation = len(feature_set ^ self.baseline)
            template_name = self.templates[tid].name
            scores.append((deviation, template_name))
        return sorted(scores, key=lambda x: (-x[0], x[1]))