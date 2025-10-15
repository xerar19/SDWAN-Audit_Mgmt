# SD-WAN Configuration Audit Manager

Herramienta profesional de auditoría de configuraciones en entornos Cisco SD-WAN (vManage/Sastre), desarrollada por el Network Automation Team. Permite analizar, comparar y exportar resultados de manera interactiva o automatizada.

## Características principales

- Auditoría completa de Device Templates y Feature Templates.
- Modo interactivo (TUI) con menús jerárquicos claros:
- Analizar → Template o Configuración.
- Comparar → Templates o Configuraciones.
- Salir o volver al menú principal en cualquier momento.
- Modo no interactivo (CLI) para integración en CI/CD o automatizaciones.
- Extracción de valores reales de configuración desde vManage.
- Exportación de resultados en formato JSON y CSV.
- Interfaz visual mejorada con Rich y Questionary.

## Requisitos
	•	Python >= 3.9
	•	Librerías principales:
	   •	rich>=14.2.0
	   •	questionary
	   •	cisco-sdwan-sdk
	   •	pandas


# Instalación

## Crear entorno virtual y activar

```bash
python3 -m venv venv
source venv/bin/activate
````

## Instalar dependencias

```bash
pip install -r requirements.txt
```


## Variables de entorno necesarias


|Variable	|Descripción	|Ejemplo|
|------------|------------|------------|
|VMANAGE_URL / VMANAGE_IP|	URL o IP de vManage|	https://vmanage.miempresa.com|
|VMANAGE_USER|	Usuario de vManage	|admin|
|VMANAGE_PASSWORD|	Password de vManage	|supersecreto|
|VMANAGE_TENANT	(Opcional)| Tenant multiempresa|	Tenant1



# Uso

## Modo interactivo (recomendado)
```
python -m src.main
```
Te guiará a través de un menú con opciones de análisis y comparación, tanto de plantillas como de configuraciones reales.

## Modo no interactivo (automatizado)
```
python -m src.main --non-interactive \
    --template-regex "^PROD_" \
    --baseline-mode majority \
    --baseline-threshold 0.9 \
    --cohort-mode deviceType \
    --export prod_audit_2024
```
## Ejemplo de salida
```
Análisis Completado
Cohorte: ISR1100X
  Templates: 18
  Baseline: 15 features
  Método: intersección exacta
Resultados exportados: audit_2024.{json,csv}
```

## Estructura del proyecto
```
src/
├── main.py                 # Punto de entrada principal
├── core/                   # Lógica de análisis y exportación
├── ui/                     # Interfaz Rich + Questionary
│   ├── renderer.py         # Renderizado visual
│   └── interactive.py      # Menú interactivo
├── models/                 # Modelos de datos (Device, Template, Cohort...)
└── config/                 # Configuraciones globales y logger
```

## Logging

El nivel de logging se controla desde el CLI o variable de entorno:
```
python -m src.main --log-level DEBUG
```
o bien:
```
export LOG_LEVEL=DEBUG
```
Los logs se almacenan en sdwan_audit.log y se muestran en pantalla con formato enriquecido (RichHandler).

## Exportación de resultados

- JSON: resultados completos de análisis por cohorte, dispositivo y baseline.
- CSV: resumen de features y desviaciones por template.

Los archivos se generan en el directorio actual con el prefijo elegido:

```
export_prefix.json
export_prefix.csv
```

⸻

# Autores
Gerardo Acevedo (@2025)

