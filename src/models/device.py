from dataclasses import dataclass

@dataclass
class Device:
    """Representación de un dispositivo en el inventario"""
    uuid: str
    hostname: str
    system_ip: str
    model: str
    site_id: str
    reachability: str
    
    def is_reachable(self) -> bool:
        return self.reachability == "reachable"
