from dataclasses import dataclass
from typing import List, Tuple, Set

@dataclass
class DeviceTemplate:
    """Representación de un Device Template"""
    template_id: str
    name: str
    device_type: str
    feature_templates: List[Tuple[str, str]]  # (name, type)
    
    def get_feature_names(self) -> Set[str]:
        """Retorna solo los nombres de Feature Templates"""
        return {name for name, _ in self.feature_templates}
