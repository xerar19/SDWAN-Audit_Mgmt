import re
import math
from collections import Counter, defaultdict
from typing import Dict, Set, Iterable, Optional, Tuple

from src.models.device_template import DeviceTemplate
from src.models.cohort import CohortAnalysis
from src.config.settings import CONFIG, logger

class TemplateAnalyzer:
    """Motor principal de análisis de templates"""
    
    def __init__(self, client):
        self.client = client
        self.suspicious_pattern = re.compile(CONFIG.SUSPICIOUS_NAME_PATTERN, re.IGNORECASE)
    
    def build_device_template_map(
        self,
        template_ids: Set[str],
        include_controllers: bool = False
    ) -> Dict[str, DeviceTemplate]:
        """
        Construye un mapa completo de Device Templates con sus Feature Templates
        """
        logger.info("Construyendo mapa de Device Templates...")
        feature_index = self.client.get_feature_index()
        template_map = {}
        
        for tid in template_ids:
            try:
                obj = self.client.fetch_template_object(tid)
                name = obj.get("templateName", "")
                device_type = (obj.get("deviceType") or "").lower()
                
                # Filtrar controladores si es necesario
                if not include_controllers and device_type in CONFIG.CONTROLLER_TYPES:
                    logger.debug(f"Excluyendo controlador: {name}")
                    continue
                
                # Extraer Feature Templates
                general_templates = obj.get("generalTemplates", []) or []
                features = []
                
                for gen_tmpl in general_templates:
                    fid = gen_tmpl.get("templateId") or gen_tmpl.get("id")
                    fname = gen_tmpl.get("templateName") or gen_tmpl.get("name")
                    ftype = gen_tmpl.get("templateType") or ""
                    
                    # Resolver nombre desde índice si es necesario
                    if (not fname or fname == fid) and fid in feature_index:
                        fname, resolved_type = feature_index[fid]
                        if not ftype:
                            ftype = resolved_type
                    
                    features.append((fname or fid or "UNKNOWN", ftype))
                
                template_map[tid] = DeviceTemplate(
                    template_id=tid,
                    name=name,
                    device_type=device_type,
                    feature_templates=features
                )
                
            except Exception as e:
                logger.warning(f"Error procesando template {tid}: {e}")
                continue
        
        logger.info(f"{len(template_map)} Device Templates procesados")
        return template_map
    
    def calculate_baseline(
        self,
        feature_sets: Dict[str, Set[str]],
        mode: str = "majority",
        threshold: float = 0.80
    ) -> Tuple[Set[str], str]:
        """
        Calcula el baseline de Feature Templates
        
        Args:
            feature_sets: Diccionario {template_id: set_of_features}
            mode: 'majority' o 'intersection'
            threshold: Umbral para modo mayoría (0.0-1.0)
        
        Returns:
            (baseline_set, descripción_método)
        """
        if not feature_sets:
            return set(), "conjunto vacío"
        
        if mode == "intersection":
            logger.info("Calculando baseline por intersección exacta...")
            baseline = set.intersection(*feature_sets.values()) if feature_sets else set()
            return baseline, "intersección exacta"
        
        # Modo mayoría
        logger.info(f"Calculando baseline por mayoría (≥{int(threshold*100)}%)...")
        counter = Counter()
        for feature_set in feature_sets.values():
            counter.update(feature_set)
        
        total_templates = len(feature_sets)
        min_occurrences = max(1, int(math.ceil(threshold * total_templates - 1e-9)))
        
        baseline = {feature for feature, count in counter.items() if count >= min_occurrences}
        return baseline, f"mayoría ≥ {int(threshold*100)}%"
    
    def create_cohorts(
        self,
        template_ids: Iterable[str],
        template_map: Dict[str, DeviceTemplate],
        mode: str = "deviceType",
        regex_pattern: Optional[str] = None
    ) -> Dict[str, list]:
        """
        Agrupa Device Templates en cohortes
        
        Args:
            template_ids: IDs de templates a agrupar
            template_map: Mapa de templates
            mode: 'deviceType', 'regex' o 'none'
            regex_pattern: Patrón regex para modo 'regex'
        
        Returns:
            {cohort_label: [template_ids]}
        """
        cohorts = defaultdict(list)
        
        if mode == "none":
            cohorts["all"] = list(template_ids)
            return dict(cohorts)
        
        if mode == "deviceType":
            logger.info("Agrupando por deviceType...")
            for tid in template_ids:
                device_type = template_map[tid].device_type or "unknown"
                cohorts[device_type].append(tid)
        
        elif mode == "regex":
            if not regex_pattern:
                logger.warning("Modo regex sin patrón, usando 'all'")
                cohorts["all"] = list(template_ids)
                return dict(cohorts)
            
            logger.info(f"Agrupando por regex: {regex_pattern}")
            try:
                pattern = re.compile(regex_pattern)
                for tid in template_ids:
                    name = template_map[tid].name
                    match = pattern.search(name or "")
                    
                    if match:
                        # Usar primer grupo de captura si existe, sino el match completo
                        label = match.group(1) if match.groups() else match.group(0)
                    else:
                        label = "no-match"
                    
                    cohorts[label].append(tid)
            except re.error as e:
                logger.error(f"Regex inválido: {e}")
                cohorts["all"] = list(template_ids)
        
        logger.info(f"{len(cohorts)} cohortes creadas")
        return dict(cohorts)
    
    def analyze_cohorts(
        self,
        cohorts: Dict[str, list],
        template_map: Dict[str, DeviceTemplate],
        baseline_mode: str = "majority",
        baseline_threshold: float = 0.80
    ) -> Dict[str, CohortAnalysis]:
        """
        Analiza cada cohorte y calcula su baseline
        """
        logger.info("Analizando cohortes...")
        results = {}
        
        for label, template_ids in cohorts.items():
            # Construir sets de features para esta cohorte
            feature_sets = {
                tid: template_map[tid].get_feature_names()
                for tid in template_ids
            }
            
            # Calcular baseline
            baseline, method = self.calculate_baseline(
                feature_sets,
                mode=baseline_mode,
                threshold=baseline_threshold
            )
            
            # Crear análisis
            analysis = CohortAnalysis(
                label=label,
                baseline=baseline,
                baseline_method=method,
                templates={tid: template_map[tid] for tid in template_ids},
                feature_sets=feature_sets
            )
            
            results[label] = analysis
            logger.info(f"  Cohorte '{label}': {len(template_ids)} templates, "
                       f"{len(baseline)} features en baseline")
        
        return results
    
    def is_suspicious_feature(self, feature_name: str) -> bool:
        """Detecta si un Feature Template tiene nombre sospechoso"""
        return bool(self.suspicious_pattern.search(feature_name))
