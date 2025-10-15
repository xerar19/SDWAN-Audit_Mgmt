from dataclasses import dataclass
from typing import Dict, Set, List, Tuple
from src.models.device_template import DeviceTemplate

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
