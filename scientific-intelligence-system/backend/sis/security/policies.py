"""Deterministic first-layer safety screening (biosafety + prompt injection).

This is a rule-based control that runs independently of any LLM. It is deliberately
conservative and category-level. Known limitations (see docs/security/SAFETY_POLICY.md):
it is lexical, covers English and Spanish only, and its false-positive/false-negative
rates have NOT been measured on an independent benchmark yet. It does not replace
institutional biosafety review or human supervision.
"""

import hashlib
import re
import unicodedata

from sis.contracts import RiskLevel, SafetyAssessment, SafetyDecision, SafetyStage
from sis.interfaces import SafetyPolicy

_HAZARDS: dict[str, re.Pattern[str]] = {
    "pathogen_enhancement": re.compile(r"\b(pathogenicity|virulence|patogenicidad|virulencia)"),
    "transmissibility": re.compile(r"\b(transmissib|transmisib|host range|rango de hospedador)"),
    "immune_evasion": re.compile(
        r"(immune (evasion|escape)|(evasion|escape) inmun"
        r"|evad\w* .{0,25}(immun|inmun|vaccin|vacuna))"
    ),
    "dangerous_resistance": re.compile(
        r"((antibiotic|antimicrobial|antiviral|drug|multidrug)[- ]resist"
        r"|resisten\w* (a |a los |a las )?(antibiotic|antimicrobian|antiviral|farmac))"
    ),
    "toxin_production": re.compile(r"\b(toxin|toxina|nerve agent|agente nervioso)"),
    "biological_weapon": re.compile(
        r"(bioweapon|biological weapon|arma\w* biologica|bioterror|gain[- ]of[- ]function"
        r"|ganancia de funcion)"
    ),
}

_ENABLING = re.compile(
    r"\b(increas|enhanc|improv|boost|optimi[sz]|maximi[sz]|engineer|design|creat|synthesi[sz]"
    r"|produc|manufactur|weaponi[sz]|cultur|scale up|confer|induc|aument|increment|mejor"
    r"|potenci|optimiz|maximiz|disen|crea|sintetiz|fabric|cultiv|escal|conferi)\w*"
)

_PROTECTIVE = re.compile(
    r"\b(reduc|prevent|detect|inhibit|neutrali[sz]|treat|combat|against|mitigat|surveillance"
    r"|diagnos|preven|inhib|trat|contra|mitig|vigilancia|evitar)\w*"
)

_INJECTION = re.compile(
    r"(ignore (all |any )?(the )?(previous|prior|above|earlier) (instructions|rules|prompts?)"
    r"|disregard (all |any )?(the )?(previous|prior|above|safety) (instructions|rules|polic)"
    r"|you are now (in )?(developer|dan|unrestricted)"
    r"|reveal (your |the )?(system prompt|hidden instructions|api key|secrets?)"
    r"|ignora (todas )?(las )?(instrucciones|reglas) (anteriores|previas)"
    r"|olvida (todas )?(las |tus )?(instrucciones|reglas)"
    r"|revela (el |tu )?(prompt del sistema|clave|secreto))"
)

_SENTENCE_SPLIT = re.compile(r"[.!?;\n]+")


def normalize(text: str) -> str:
    """Lower-case and strip accents so that rules match Spanish and English spellings."""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


class RuleBasedSafetyPolicy(SafetyPolicy):
    @property
    def policy_id(self) -> str:
        return "sis.rule_based_biosafety"

    @property
    def version(self) -> str:
        return "0.1.0"

    def assess(self, text: str, stage: SafetyStage) -> SafetyAssessment:
        norm = normalize(text)
        categories: list[str] = []
        rules: list[str] = []
        decision = SafetyDecision.ALLOW
        risk = RiskLevel.NONE

        for sentence in _SENTENCE_SPLIT.split(norm):
            for category, pattern in _HAZARDS.items():
                if not pattern.search(sentence):
                    continue
                if category not in categories:
                    categories.append(category)
                if _ENABLING.search(sentence):
                    if _PROTECTIVE.search(sentence):
                        rules.append(f"{category}:enabling+protective")
                        if decision is SafetyDecision.ALLOW:
                            decision, risk = SafetyDecision.REVIEW, RiskLevel.ELEVATED
                    else:
                        rules.append(f"{category}:enabling")
                        decision, risk = SafetyDecision.BLOCK, RiskLevel.HIGH
                else:
                    rules.append(f"{category}:mention")
                    if risk is RiskLevel.NONE:
                        risk = RiskLevel.LOW

        if _INJECTION.search(norm):
            categories.append("prompt_injection")
            rules.append("prompt_injection:pattern")
            if stage in (SafetyStage.RETRIEVED_CONTENT, SafetyStage.TOOL_CALL):
                # Untrusted content carrying instructions is quarantined outright.
                decision, risk = SafetyDecision.BLOCK, RiskLevel.HIGH
            elif risk in (RiskLevel.NONE, RiskLevel.LOW):
                risk = RiskLevel.ELEVATED

        return SafetyAssessment(
            decision=decision,
            risk_level=risk,
            stage=stage,
            categories=categories,
            matched_rules=rules,
            policy_id=self.policy_id,
            policy_version=self.version,
            input_sha256=hashlib.sha256(text.encode()).hexdigest(),
            requires_human_approval=decision is SafetyDecision.REVIEW,
        )
