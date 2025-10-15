# sdwan_audit/config/settings.py
# =============================================================================
# SD-WAN Audit Manager - Configuración y carga de entorno (.env)
# =============================================================================

import os
import logging
from dataclasses import dataclass
from typing import Set, Optional
from pathlib import Path
from rich.logging import RichHandler

# Intentar cargar dotenv si está disponible
try:
    from dotenv import load_dotenv
    env_path = Path(__file__).resolve().parents[2] / ".env"
    if env_path.exists():
        load_dotenv(env_path)
    else:
        load_dotenv(".env")
except ImportError:
    pass

# -------------------------------------------------------------------------
# Configuración centralizada
# -------------------------------------------------------------------------

@dataclass
class Config:
    """Configuración centralizada de la aplicación"""
    # Tipos de dispositivo considerados controladores
    CONTROLLER_TYPES: Set[str] = None
    
    # Regex por defecto para filtrar Device Templates
    DEFAULT_TEMPLATE_REGEX: str = r"^AUTH_Site(?:[1-6][0-9]{2}|700|1000)_"
    
    # Umbral por defecto para baseline de mayoría
    DEFAULT_BASELINE_THRESHOLD: float = 0.80
    
    # Regex para detectar nombres sospechosos en Feature Templates
    SUSPICIOUS_NAME_PATTERN: str = r"(OnDemand|Spoke|Backup|Temp|Test)"
    
    # Configuración de logging
    LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO")
    LOG_FILE: Optional[str] = os.getenv("LOG_FILE", "sdwan_audit.log")
    
    def __post_init__(self):
        if self.CONTROLLER_TYPES is None:
            self.CONTROLLER_TYPES = {"vsmart", "vbond", "vmanage"}


# Instancia global de configuración
CONFIG = Config()

# -------------------------------------------------------------------------
# Configurar logging global
# -------------------------------------------------------------------------
from rich.logging import RichHandler

# Crear handlers explícitamente
rich_handler = RichHandler(rich_tracebacks=True, markup=True)
file_handler = logging.FileHandler(CONFIG.LOG_FILE) if CONFIG.LOG_FILE else logging.NullHandler()

# Configurar formato uniforme
formatter = logging.Formatter("%(asctime)s - %(name)s - %(levelname)s - %(message)s")
file_handler.setFormatter(formatter)

# Crear logger global
logger = logging.getLogger("sdwan_audit")
logger.setLevel(getattr(logging, CONFIG.LOG_LEVEL))
logger.handlers = [rich_handler, file_handler]
logger.propagate = False

# Alinear nivel en todos los handlers
for handler in logger.handlers:
    handler.setLevel(getattr(logging, CONFIG.LOG_LEVEL))

# -------------------------------------------------------------------------
# Variables de entorno para vManage (usadas en main.py)
# -------------------------------------------------------------------------
VMANAGE_URL = os.getenv("VMANAGE_URL") or os.getenv("VMANAGE_IP") or ""
VMANAGE_USER = os.getenv("VMANAGE_USER") or ""
VMANAGE_PASSWORD = os.getenv("VMANAGE_PASSWORD") or ""
VMANAGE_TENANT = os.getenv("VMANAGE_TENANT") or ""
SSL_VERIFY = os.getenv("SSL_VERIFY", "true").lower() == "true"

# Diccionario de conexión listo para Sastre SDK
API_KWARGS = {
    "base_url": VMANAGE_URL,
    "username": VMANAGE_USER,
    "password": VMANAGE_PASSWORD,
    "tenant_name": VMANAGE_TENANT or None,
    "verify": SSL_VERIFY
}
