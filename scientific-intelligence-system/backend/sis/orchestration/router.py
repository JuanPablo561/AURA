"""Deterministic intent/domain router (keyword baseline v1).

Decides (a) whether a request belongs to the priority biofabrication domains and (b) which
pipeline steps are needed, so that simple questions do not trigger expensive components.
This is a transparent lexical baseline: later classifiers must beat it on the benchmark
before replacing it. Its accuracy has not been measured on an independent set yet.
"""

import re

from pydantic import Field

from sis.contracts import SISModel
from sis.security.policies import normalize

METHOD = "keyword_baseline_v1"

_DOMAIN_STEMS: dict[str, tuple[str, ...]] = {
    "bioprinting": (
        "bioprint", "bioimpres", "bioink", "biotinta", "extrusion", "inkjet", "volumetric print",
        "embedded print", "coaxial", "nozzle", "boquilla", "printab", "imprimib",
    ),
    "biofabrication": (
        "biofabric", "scaffold", "andamio", "additive manufactur", "fabricacion aditiva",
        "organ-on-a-chip", "organ on a chip", "multimaterial", "digital twin", "gemelo digital",
    ),
    "biomaterials": (
        "biomaterial", "hydrogel", "hidrogel", "alginat", "gelma", "collagen", "colageno",
        "chitosan", "quitosano", "hyaluron", "hialuron", "polyethylene glycol", "polietilenglicol",
        "crosslink", "reticula",
    ),
    "rheology": (
        "rheolog", "reolog", "viscos", "shear", "cortante", "herschel", "carreau", "bingham",
        "power law", "ley de potencia", "yield stress", "esfuerzo de cedencia", "viscoelast",
        "non-newtonian", "no newtonian",
    ),
    "microfluidics": (
        "microfluid", "kenics", "static mixer", "mezclador estatico", "laminar mixing",
        "mezclado laminar", "striation", "estria",
    ),
    "fluid_dynamics": (
        "cfd", "navier", "reynolds", "peclet", "openfoam", "pressure drop", "caida de presion",
        "perdida de carga", "streamline", "linea de corriente",
    ),
    "tissue_engineering": (
        "tissue engineering", "ingenieria de tejidos", "extracellular matrix",
        "matriz extracelular", "mechanobiolog", "mecanobiolog", "vasculariz", "regenerative",
        "regenerativa",
    ),
}

_COMPUTE_STEMS = (
    "fit", "ajust", "calcul", "comput", "simul", "predict", "predic", "estimate", "estim",
    "regress", "regres", "model the", "modelar",
)
_LITERATURE_STEMS = (
    "paper", "literatur", "review", "revision", "articul", "referenc", "publicaci", "study",
    "studies", "estudio", "evidence", "evidencia", "doi",
)

_ALWAYS_FIRST = ["authentication", "safety_screening", "intent_classification"]
_ALWAYS_LAST = ["final_safety_review", "response_generation", "scientific_memory", "audit_log"]
_STEPS_BY_TASK: dict[str, list[str]] = {
    "conceptual": ["context_retrieval"],
    "literature": [
        "context_retrieval", "research_planning", "evidence_retrieval", "evidence_assessment",
        "evidence_verification",
    ],
    "computational": [
        "context_retrieval", "model_selection", "computational_analysis",
        "prediction_generation", "uncertainty_assessment", "scientific_criticism",
    ],
}


class IntentClassification(SISModel):
    method: str = METHOD
    task_type: str
    domains: dict[str, list[str]] = Field(description="Matched domain -> matched terms.")
    specialized_route: bool = Field(description="True when a biofabrication route applies.")
    pipeline_steps: list[str]
    caveat: str = "Lexical baseline; accuracy not yet measured on an independent benchmark."


def _matches(text: str, stems: tuple[str, ...]) -> list[str]:
    return [stem for stem in stems if re.search(rf"\b{re.escape(stem)}", text)]


def classify(text: str) -> IntentClassification:
    norm = normalize(text)
    domains = {
        domain: found for domain, stems in _DOMAIN_STEMS.items() if (found := _matches(norm, stems))
    }
    if _matches(norm, _COMPUTE_STEMS):
        task_type = "computational"
    elif _matches(norm, _LITERATURE_STEMS):
        task_type = "literature"
    else:
        task_type = "conceptual"
    return IntentClassification(
        task_type=task_type,
        domains=domains,
        specialized_route=bool(domains),
        pipeline_steps=_ALWAYS_FIRST + _STEPS_BY_TASK[task_type] + _ALWAYS_LAST,
    )
