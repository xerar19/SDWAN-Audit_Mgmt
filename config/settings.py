# sdwan_audit/config/settings.py
# =============================================================================
# SD-WAN Audit Manager - Configuración y carga de entorno (.env)
# =============================================================================

import os
from dotenv import load_dotenv
from pathlib import Path
import questionary
import logging
from rich.logging import RichHandler

# -------------------------------------------------------------------------
# 1. Cargar archivo .env si existe
# -------------------------------------------------------------------------
env_path = Path(__file__).resolve().parents[1] / ".env"
if env_path.exists():
    load_dotenv(env_path)
else:
    # Buscar en el directorio actual (por si se ejecuta desde raíz)
    load_dotenv(".env")

# -------------------------------------------------------------------------
# 2. Leer variables de entorno (o pedirlas si faltan)
# -------------------------------------------------------------------------

def get_env_var(key: str, prompt_text: str, default: str = "", secret: bool = False) -> str:
    """Lee una variable de entorno o la solicita por CLI si no está definida."""
    value = os.getenv(key)
    if not value:
        if secret:
            value = questionary.password(f"{prompt_text}:").ask()
        else:
            value = questionary.text(f"{prompt_text}:", default=default).ask()
    return value


VMANAGE_URL = get_env_var("VMANAGE_URL", "URL o IP de vManage", default="https://vmanage.example.com")
VMANAGE_USER = get_env_var("VMANAGE_USER", "Usuario vManage")
VMANAGE_PASSWORD = get_env_var("VMANAGE_PASSWORD", "Password vManage", secret=True)
VMANAGE_TENANT = os.getenv("VMANAGE_TENANT", "")

# -------------------------------------------------------------------------
# 3. Otras configuraciones
# -------------------------------------------------------------------------

LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
LOG_FILE = os.getenv("LOG_FILE", "sdwan_audit.log")

DEFAULT_TEMPLATE_REGEX = os.getenv("DEFAULT_TEMPLATE_REGEX", r"^AUTH_Site(?:[1-6][0-9]{2}|700|1000)_")
DEFAULT_BASELINE_THRESHOLD = float(os.getenv("DEFAULT_BASELINE_THRESHOLD", "0.8"))
SSL_VERIFY = os.getenv("SSL_VERIFY", "true").lower() == "true"

# -------------------------------------------------------------------------
# 4. Configurar logging global
# -------------------------------------------------------------------------
logging.basicConfig(
    level=getattr(logging, LOG_LEVEL),
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[
        RichHandler(rich_tracebacks=True, markup=True),
        logging.FileHandler(LOG_FILE) if LOG_FILE else logging.NullHandler()
    ]
)

logger = logging.getLogger("sdwan_audit")

# -------------------------------------------------------------------------
# 5. Exportar diccionario de conexión listo para Sastre SDK
# -------------------------------------------------------------------------
API_KWARGS = {
    "base_url": VMANAGE_URL,
    "username": VMANAGE_USER,
    "password": VMANAGE_PASSWORD,
    "tenant_name": VMANAGE_TENANT or None,
    "verify": SSL_VERIFY
}