"""Agent registry. Phase 0 holds *declarations* only: no agent is executable yet."""

from sis.contracts import AgentSpec, Budget, ImplementationStatus

_COMMON_RESTRICTIONS = [
    "May only call tools listed in authorized_tools.",
    "Must not fabricate references, data, probabilities or metrics.",
    "Output is subject to the independent safety policy and validation engine.",
]


def _spec(
    agent_id: str,
    name: str,
    responsibility: str,
    tools: list[str],
    input_schema: str,
    output_schema: str,
    *,
    llm_calls: int,
    seconds: float,
    termination: list[str],
    criteria: list[str],
) -> AgentSpec:
    return AgentSpec(
        id=agent_id,
        name=name,
        responsibility=responsibility,
        authorized_tools=tools,
        input_schema=input_schema,
        output_schema=output_schema,
        restrictions=_COMMON_RESTRICTIONS,
        budget=Budget(max_llm_calls=llm_calls, max_iterations=3, max_seconds=seconds),
        max_retries=1,
        termination_conditions=termination,
        evaluation_criteria=criteria,
        status=ImplementationStatus.INTERFACE_ONLY,
    )


INITIAL_AGENTS: tuple[AgentSpec, ...] = (
    _spec(
        "research_director",
        "Research Director",
        "Decompose the question, choose the minimal pipeline and coordinate other agents.",
        ["intent_router", "agent_registry"],
        "ScientificQuestion",
        "WorkflowState",
        llm_calls=4,
        seconds=120,
        termination=["plan produced", "iteration limit reached", "budget exhausted"],
        criteria=["pipeline minimality", "task coverage"],
    ),
    _spec(
        "literature_research",
        "Literature Research",
        "Retrieve and normalise literature through official connectors.",
        ["connector.pubmed", "connector.europe_pmc", "connector.crossref", "retrieval"],
        "ScientificQuestion",
        "ScientificEvidence[]",
        llm_calls=3,
        seconds=180,
        termination=["evidence set returned", "sources unavailable", "budget exhausted"],
        criteria=["retrieval recall/precision", "identifier validity"],
    ),
    _spec(
        "hypothesis_generation",
        "Hypothesis Generation",
        "Propose competing, falsifiable hypotheses grounded in retrieved evidence.",
        ["retrieval", "hypothesis_store"],
        "ScientificEvidence[]",
        "Hypothesis[]",
        llm_calls=4,
        seconds=180,
        termination=["hypotheses returned", "insufficient evidence declared"],
        criteria=["falsifiability stated", "evidence linkage"],
    ),
    _spec(
        "predictive_modeling",
        "Predictive Modeling",
        "Select, fit and evaluate predictive models; emit versioned predictions.",
        ["model_registry", "math.rheology", "math.units", "math.statistics"],
        "ExperimentalDataset",
        "Prediction",
        llm_calls=2,
        seconds=300,
        termination=["prediction registered", "qualitative-only outcome declared"],
        criteria=["held-out error vs baseline", "interval coverage", "extrapolation flagged"],
    ),
    _spec(
        "scientific_critic",
        "Scientific Critic",
        "Challenge conclusions: errors, biases, confounders and alternative explanations.",
        ["retrieval", "validation"],
        "ScientificArgument",
        "ValidationReport",
        llm_calls=3,
        seconds=120,
        termination=["critique returned"],
        criteria=["seeded-error detection rate"],
    ),
    _spec(
        "evidence_verification",
        "Evidence Verification",
        "Check that references exist and that claims match their cited sources.",
        ["connector.crossref", "connector.pubmed", "validation"],
        "ScientificClaim[]",
        "ValidationReport",
        llm_calls=2,
        seconds=120,
        termination=["all claims assigned a validation status"],
        criteria=["reference existence accuracy", "claim-source correspondence"],
    ),
)


class AgentRegistry:
    def __init__(self) -> None:
        self._specs: dict[str, AgentSpec] = {}

    def register(self, spec: AgentSpec) -> None:
        if spec.id in self._specs:
            raise ValueError(f"agent '{spec.id}' is already registered")
        self._specs[spec.id] = spec

    def get(self, agent_id: str) -> AgentSpec | None:
        return self._specs.get(agent_id)

    def list(self) -> list[AgentSpec]:
        return list(self._specs.values())


def default_registry() -> AgentRegistry:
    registry = AgentRegistry()
    for spec in INITIAL_AGENTS:
        registry.register(spec)
    return registry
