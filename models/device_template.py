from dataclasses import dataclass
from typing import List, Tuple, Set

@dataclass
class DeviceTemplate:
    template_id: str
    name: str
    device_type: str
    feature_templates: List[Tuple[str, str]]

    def get_feature_names(self) -> Set[str]:
        return {name for name, _ in self.feature_templates}