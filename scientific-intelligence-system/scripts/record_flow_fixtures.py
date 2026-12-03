"""Record the Europe PMC answers the literature flow needs (makes live network calls).

Usage:  python scripts/record_flow_fixtures.py

Runs the real flow (in-memory repository) for the recorded search query. Every request
is first offered to the replay transport used by the tests; only requests that are not
recorded yet go to the network, and their real answers are saved:
- record look-ups  -> tests/fixtures/europepmc/flow_*.json   (trimmed like the others)
- full texts       -> tests/fixtures/europepmc/fulltext/<PMCID>.xml, an excerpt (front
  matter + first body sections) with <PMCID>.json naming the article and its licence.
  The flow requests full text only for open-access Creative Commons articles.

Resumable: run again after an outage; what is on disk is replayed, not fetched again.
"""

import json
import re
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))

from tests.literature_replay import SEARCH_QUERY, replay_transport  # noqa: E402

from record_literature_fixtures import trim_epmc, trim_full_text  # noqa: E402
from sis.connectors.crossref import CrossrefConnector, user_agent  # noqa: E402
from sis.connectors.europepmc import EuropePmcConnector  # noqa: E402
from sis.connectors.http import HttpClient  # noqa: E402
from sis.connectors.pubmed import PubMedConnector  # noqa: E402
from sis.contracts import Provenance, ResearchProject  # noqa: E402
from sis.core.config import Settings  # noqa: E402
from sis.repositories.memory import InMemoryRepository  # noqa: E402
from sis.security.policies import RuleBasedSafetyPolicy  # noqa: E402
from sis.services.literature_flow import run_literature_flow  # noqa: E402
from sis.services.retrieval import LibrarySparseRetrieval  # noqa: E402

EPMC = ROOT / "tests" / "fixtures" / "europepmc"
PER_SOURCE_LIMIT, MAX_DOCUMENTS = 3, 5


class ReplayThenRecord(httpx.BaseTransport):
    def __init__(self) -> None:
        self._live = httpx.HTTPTransport()
        self.recorded: list[str] = []

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        try:
            return replay_transport().handle_request(request)
        except AssertionError:
            pass
        if request.url.host != "www.ebi.ac.uk":
            raise AssertionError(f"unexpected unrecorded request: {request.url}")
        response = self._live.handle_request(request)
        response.read()
        if response.status_code != 200:
            return response
        path = request.url.path
        if path.endswith("/fullTextXML"):
            pmcid = path.split("/")[-2]
            (EPMC / "fulltext").mkdir(exist_ok=True)
            (EPMC / "fulltext" / f"{pmcid}.xml").write_text(
                trim_full_text(response.text), encoding="utf-8"
            )
            self.recorded.append(f"fulltext/{pmcid}.xml")
        else:
            params = dict(request.url.params)
            name = "flow_" + re.sub(r"[^a-z0-9]+", "_", params.get("query", "").lower())[:60]
            (EPMC / f"{name.strip('_')}.json").write_text(json.dumps({
                "path": path, "params": params, "status": 200,
                "body": trim_epmc(response.json()),
            }, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
            self.recorded.append(f"{name}.json")
        return response


def main() -> int:
    settings = Settings()
    transport = ReplayThenRecord()

    def client(base_url: str) -> HttpClient:
        return HttpClient(base_url, user_agent=user_agent(), timeout_seconds=90,
                          min_interval_seconds=0.5, cache_ttl_seconds=0, transport=transport)

    clients = [client(settings.crossref_base_url), client(settings.europepmc_base_url),
               client(settings.pubmed_base_url)]
    europepmc = EuropePmcConnector(clients[1])
    repository = InMemoryRepository()
    project = repository.add_project(ResearchProject(
        name="flow recording", owner_id="recorder",
        provenance=Provenance(source="script", created_by="record_flow_fixtures"),
    ))
    report = run_literature_flow(
        SEARCH_QUERY, project_id=project.id, user_id="recorder",
        sources=[CrossrefConnector(clients[0]), europepmc, PubMedConnector(clients[2])],
        europepmc=europepmc, repository=repository,
        retrieval=LibrarySparseRetrieval(repository), safety=RuleBasedSafetyPolicy(),
        per_source_limit=PER_SOURCE_LIMIT, max_documents=MAX_DOCUMENTS,
    )
    for http in clients:
        http.close()

    for item in report.documents:
        document = item.document
        target = EPMC / "fulltext" / f"{document.pmcid}.json"
        if item.full_text == "ingested" and not target.exists():
            target.write_text(json.dumps({
                "pmcid": document.pmcid, "doi": document.doi, "title": document.title,
                "authors": document.authors, "licence": document.license,
                "note": f"{document.pmcid}.xml is an excerpt (front matter and first body "
                        "sections) of this open-access article, reproduced under its licence.",
            }, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"{item.full_text:<20} {document.pmcid or '-':<12} {document.doi or '-':<34} "
              f"fragments={item.fragments_stored} hits={len(item.hits)} "
              f"found_by={[(f.source, f.rank) for f in item.found_by]} {item.full_text_detail}")
    print("complete:", report.complete, "| newly recorded:", transport.recorded)
    return 0 if report.complete else 1


if __name__ == "__main__":
    raise SystemExit(main())
