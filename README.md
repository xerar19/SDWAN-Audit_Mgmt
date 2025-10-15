# CORRECCIÓN: BadTenantException en vManage no multi-tenant
# ============================================================================

## PROBLEMA
El error "BadTenantException: Tenant is only applicable to provider accounts 
in multi-tenant deployments" ocurre cuando se pasa un valor vacío ("") como 
tenant_name a un vManage que NO es multi-tenant.

## SOLUCIÓN

### 1. Reemplaza src/config/settings.py
   - Archivo corregido: settings.py
   - Cambio clave 1: VMANAGE_TENANT = os.getenv("VMANAGE_TENANT") or None
   - Cambio clave 2: VMANAGE_URL se construye correctamente desde VMANAGE_IP + puerto

### 2. Corrige src/main.py en dos lugares:
   
   a) Línea ~154 (función run_interactive):
      tenant = os.getenv("VMANAGE_TENANT") or None
   
   b) Línea ~220 (función run_non_interactive):
      tenant = os.getenv("VMANAGE_TENANT") or None

### 3. Actualiza tu archivo .env
   - Si NO usas multi-tenant: COMENTA o ELIMINA la línea VMANAGE_TENANT
   - Si usas multi-tenant: Déjala con el valor del tenant
   - Ver ejemplo en: .env.example

## ARCHIVOS GENERADOS
- settings.py                    → Reemplaza src/config/settings.py
- main_py_corrections.txt        → Guía para corregir main.py
- .env.example                   → Plantilla para tu archivo .env

## CÓMO APLICAR
1. cp settings.py src/config/settings.py
2. Edita src/main.py según main_py_corrections.txt
3. Revisa tu .env y quita/comenta VMANAGE_TENANT si no lo usas
4. Ejecuta: python -m src.main

## VERIFICACIÓN
Después de aplicar los cambios, el código debería manejar correctamente:
- VMANAGE_TENANT vacío → None (no se pasa a la API)
- VMANAGE_TENANT con valor → Se pasa a la API
- VMANAGE_TENANT no definido → None (no se pasa a la API)
- VMANAGE_URL definida → Se usa directamente
- VMANAGE_IP definida → Se construye https://IP:PUERTO (puerto por defecto 443)

## DETALLES TÉCNICOS

### Corrección 1: VMANAGE_TENANT
```python
# ANTES (causaba BadTenantException):
VMANAGE_TENANT = os.getenv("VMANAGE_TENANT") or ""  # "" no es válido

# DESPUÉS:
VMANAGE_TENANT = os.getenv("VMANAGE_TENANT") or None  # None = sin tenant
```

### Corrección 2: VMANAGE_URL desde VMANAGE_IP
```python
# ANTES (faltaba esquema y puerto):
VMANAGE_URL = os.getenv("VMANAGE_URL") or os.getenv("VMANAGE_IP") or ""

# DESPUÉS:
VMANAGE_URL = os.getenv("VMANAGE_URL")
if not VMANAGE_URL:
    vmanage_ip = os.getenv("VMANAGE_IP")
    if vmanage_ip:
        vmanage_port = os.getenv("VMANAGE_PORT", "443")
        VMANAGE_URL = f"https://{vmanage_ip}:{vmanage_port}"
```