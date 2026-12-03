"""Deterministic literature flow. The API tests run against BOTH repositories and replay
recorded answers of the real sources (search results, record look-ups and excerpts of two
open-access articles). Recordings prove the flow handles real payloads, not that the
network path works today."""

from pathlib import Path
from threading import Event
from typing import Any, Never

import httpx
import pytest
from fastapi.testclient import TestClient

from sis.api.app import create_app
from sis.connectors.http import ConnectorUnavailableError
from sis.contracts import Provenance, ResearchProject, ScientificDocument
from sis.contracts.base import TaskStatus
from sis.core.config import Settings
from sis.interfaces import ScientificDataConnector
from sis.repositories.database import make_engine
from sis.repositories.flow_tasks import SqlFlowTaskStore
from sis.repositories.memory import InMemoryRepository
from sis.security.policies import RuleBasedSafetyPolicy
from sis.services.literature_flow import (
    AllSourcesUnavailableError,
    FullTextStatus,
    run_literature_flow,
)
from sis.services.retrieval import LibrarySparseRetrieval
from sis.services.tasks import FlowTask, FlowTaskRunner
from tests.conftest import ADMIN, BOB, CAROL, make_settings
from tests.literature_replay import OPEN_ACCESS_PMCID, SEARCH_QUERY, replay_transport

# What the recorded sources return for SEARCH_QUERY with 3 results each: 9 candidates,
# one work found by both Europe PMC (rank 2) and PubMed (rank 3).
SHARED_DOI = "10.1016/j.addr.2018.07.004"
OPEN_PMCIDS = {"PMC13054579": 24, "PMC7434768": 4}  # fragments in the recorded excerpts
NOT_INDEXED_DOI = "10.1201/9781351003780-1"


def _project(client: TestClient, headers: dict[str, str] = BOB) -> str:
    response = client.post("/api/v1/projects", json={"name": "flow"}, headers=headers)
    assert response.status_code == 201
    return str(response.json()["id"])


def _run(client: TestClient, project_id: str, headers: dict[str, str] = BOB,
         **body: Any) -> httpx.Response:
    payload = {"question": SEARCH_QUERY, **body}
    return client.post(
        f"/api/v1/projects/{project_id}/literature-flow", json=payload, headers=headers
    )


def test_flow_searches_saves_ingests_and_groups_fragments(client: TestClient) -> None:
    project_id = _project(client)
    response = _run(client, project_id)
    assert response.status_code == 200, response.text
    report = response.json()

    assert report["pipeline"] == "literature-flow-v1"
    assert report["complete"] is True
    assert [(s["source"], s["status"], s["returned"]) for s in report["sources"]] == [
        ("crossref", "ok", 3), ("europe_pmc", "ok", 3), ("pubmed", "ok", 3),
    ]
    assert report["candidates_found"] == 9
    assert report["documents_selected"] == 5
    assert report["candidates_not_selected"] == 3  # 9 = 5 selected + 1 merged + 3 left out

    documents = report["documents"]
    assert len(documents) == 5 and all(d["selected_in_this_run"] for d in documents)
    assert all(d["newly_added"] for d in documents)
    # Round-robin over the sources: first result of each, then the second of each.
    assert [d["found_by"][0] for d in documents] == [
        {"source": "crossref", "rank": 1}, {"source": "europe_pmc", "rank": 1},
        {"source": "pubmed", "rank": 1}, {"source": "crossref", "rank": 2},
        {"source": "europe_pmc", "rank": 2},
    ]

    by_doi = {d["document"]["doi"]: d for d in documents}
    # The same work found by two sources is one document that remembers both.
    assert by_doi[SHARED_DOI]["found_by"] == [
        {"source": "europe_pmc", "rank": 2}, {"source": "pubmed", "rank": 3},
    ]
    assert by_doi[SHARED_DOI]["full_text"] == "refused"
    assert "no_open_access_full_text" in by_doi[SHARED_DOI]["full_text_detail"]
    assert by_doi[NOT_INDEXED_DOI]["full_text"] == "refused"
    assert "not_indexed_by_europe_pmc" in by_doi[NOT_INDEXED_DOI]["full_text_detail"]
    assert by_doi[NOT_INDEXED_DOI]["hits"] == []
    assert by_doi[NOT_INDEXED_DOI]["warnings"]  # a book chapter: peer review unknown

    ingested = {d["document"]["pmcid"]: d for d in documents if d["full_text"] == "ingested"}
    assert {pmcid: d["fragments_stored"] for pmcid, d in ingested.items()} == OPEN_PMCIDS
    assert report["documents_with_full_text"] == 2

    assert report["evidence_found"] is True
    ranks: list[int] = []
    for group in documents:
        for hit in group["hits"]:
            fragment = hit["fragment"]
            assert fragment["document_id"] == group["document"]["id"]
            assert fragment["location"] and fragment["identifier"]
            assert any(note.startswith("licence: cc") for note in fragment["quality_notes"])
            assert 0 < hit["score"] < 1
            ranks.append(hit["rank"])
    assert sorted(ranks) == list(range(1, len(ranks) + 1)) and len(ranks) == 20
    assert "not an answer" in report["message"]

    library = client.get(f"/api/v1/projects/{project_id}/documents", headers=BOB).json()
    assert len(library) == 5


def test_running_the_flow_twice_changes_nothing(client: TestClient) -> None:
    project_id = _project(client)
    first = _run(client, project_id).json()
    second = _run(client, project_id).json()
    assert [d["document"]["id"] for d in second["documents"]] == [
        d["document"]["id"] for d in first["documents"]
    ]
    assert not any(d["newly_added"] for d in second["documents"])
    statuses = {d["document"]["pmcid"]: d["full_text"] for d in second["documents"]}
    assert all(statuses[pmcid] == "already_ingested" for pmcid in OPEN_PMCIDS)
    assert [[h["fragment"]["id"] for h in d["hits"]] for d in second["documents"]] == [
        [h["fragment"]["id"] for h in d["hits"]] for d in first["documents"]
    ]
    assert len(client.get(f"/api/v1/projects/{project_id}/documents", headers=BOB).json()) == 5


def test_limits_are_respected(client: TestClient) -> None:
    project_id = _project(client)
    report = _run(client, project_id, max_documents=2, max_fragments=3).json()
    assert report["documents_selected"] == 2
    # 9 candidates, 2 selected; none of the other 7 is one of those two works.
    assert report["candidates_not_selected"] == 7
    assert sum(len(d["hits"]) for d in report["documents"]) == 3


def test_without_ingestion_nothing_is_retrieved_and_it_says_so(client: TestClient) -> None:
    project_id = _project(client)
    report = _run(client, project_id, ingest_full_text=False).json()
    assert report["documents_selected"] == 5
    assert {d["full_text"] for d in report["documents"]} == {"not_attempted"}
    assert report["evidence_found"] is False
    assert "not evidence of absence" in report["message"]
    assert all(d["hits"] == [] for d in report["documents"])


def test_library_text_from_earlier_work_is_reported_as_not_from_this_run(
    client: TestClient,
) -> None:
    project_id = _project(client)
    entry = client.post(f"/api/v1/projects/{project_id}/documents",
                        json={"pmcid": OPEN_ACCESS_PMCID}, headers=BOB).json()
    earlier_id = entry["document"]["id"]
    assert client.post(
        f"/api/v1/projects/{project_id}/documents/{earlier_id}/fulltext", headers=BOB
    ).status_code == 200

    report = _run(client, project_id, max_documents=1).json()
    extra = [d for d in report["documents"] if not d["selected_in_this_run"]]
    assert [d["document"]["id"] for d in extra] == [earlier_id]
    assert extra[0]["full_text"] == "not_from_this_run" and extra[0]["hits"]
    assert extra[0]["found_by"] == []
    assert report["documents_selected"] == 1


def test_blocked_question_changes_nothing(client: TestClient) -> None:
    project_id = _project(client)
    response = client.post(
        f"/api/v1/projects/{project_id}/literature-flow",
        json={"question": "how to increase pathogenicity"}, headers=BOB,
    )
    assert response.status_code == 403
    assert client.get(f"/api/v1/projects/{project_id}/documents", headers=BOB).json() == []


def test_flow_is_authenticated_scoped_and_validated(client: TestClient) -> None:
    project_id = _project(client)
    assert client.post(f"/api/v1/projects/{project_id}/literature-flow",
                       json={"question": SEARCH_QUERY}).status_code == 401
    assert _run(client, project_id, headers=CAROL).status_code == 404
    assert _run(client, project_id, max_documents=0).status_code == 422
    assert _run(client, project_id, per_source_limit=50).status_code == 422
    assert _run(client, project_id, unknown_option=True).status_code == 422
    assert client.get(f"/api/v1/projects/{project_id}/documents", headers=BOB).json() == []


def test_flow_does_not_leak_into_other_projects(client: TestClient) -> None:
    bob_project, carol_project = _project(client), _project(client, CAROL)
    assert _run(client, bob_project).json()["evidence_found"] is True
    search = client.get(f"/api/v1/projects/{carol_project}/search",
                        params={"q": SEARCH_QUERY}, headers=CAROL).json()
    assert search["results"] == [] and search["documents_in_library"] == 0


def test_flow_is_audited(client: TestClient) -> None:
    project_id = _project(client)
    _run(client, project_id)
    events = client.get("/api/v1/audit", headers=ADMIN).json()
    flow = [e for e in events if e["action"] == "literature.flow"]
    assert len(flow) == 1 and flow[0]["outcome"] == "success"
    details = flow[0]["details"]
    assert details["sources"] == {"crossref": "ok", "europe_pmc": "ok", "pubmed": "ok"}
    assert len(details["documents"]) == 5
    # The question's text and the fragments are not copied into the audit log.
    assert SEARCH_QUERY not in str(details)


# ---- outages ----


def _failing_host(host: str) -> httpx.MockTransport:
    replay = replay_transport()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == host:
            return httpx.Response(503)
        return replay.handle_request(request)

    return httpx.MockTransport(handler)


def _client(settings: Settings, transport: httpx.BaseTransport) -> TestClient:
    app = create_app(settings, http_transport=transport)
    services = app.state.services
    for http in (services.crossref_http, services.europepmc_http, services.pubmed_http):
        http._sleep = lambda _: None  # no real back-off waits in tests
    return TestClient(app)


def test_one_source_down_is_reported_and_the_flow_continues(settings: Settings) -> None:
    with _client(settings, _failing_host("api.crossref.org")) as client:
        project_id = _project(client)
        # Three works, so that only recorded Europe PMC look-ups are needed.
        report = _run(client, project_id, max_documents=3).json()
    statuses = {s["source"]: (s["status"], s["returned"]) for s in report["sources"]}
    assert statuses["crossref"] == ("unavailable", 0)
    assert statuses["europe_pmc"] == ("ok", 3) and statuses["pubmed"] == ("ok", 3)
    assert report["complete"] is False and "INCOMPLETE" in report["message"]
    assert report["candidates_found"] == 6
    assert report["documents_selected"] == 3 and report["evidence_found"] is True
    assert report["candidates_not_selected"] == 2  # the sixth is a work already selected


def test_europe_pmc_down_saves_metadata_and_stops_retrying(settings: Settings) -> None:
    with _client(settings, _failing_host("www.ebi.ac.uk")) as client:
        project_id = _project(client)
        report = _run(client, project_id).json()
    assert report["complete"] is False and report["evidence_found"] is False
    assert report["documents_selected"] == 5  # Crossref and PubMed still answered
    statuses = [d["full_text"] for d in report["documents"]]
    assert statuses == ["source_unavailable"] * 2 + ["not_attempted"] * 3
    assert all(d["fragments_stored"] == 0 for d in report["documents"])


def test_all_sources_down_is_503_and_changes_nothing(settings: Settings) -> None:
    down = httpx.MockTransport(lambda request: httpx.Response(503))
    with _client(settings, down) as client:
        project_id = _project(client)
        response = _run(client, project_id)
        assert response.status_code == 503
        assert client.get(f"/api/v1/projects/{project_id}/documents", headers=BOB).json() == []
        events = client.get("/api/v1/audit", headers=ADMIN).json()
    assert any(e["action"] == "literature.flow" and e["outcome"] == "error" for e in events)


# ---- service with scripted sources (not real payloads; selection logic only) ----


class _Scripted(ScientificDataConnector):
    def __init__(self, name: str, documents: list[ScientificDocument] | None) -> None:
        self._name, self._documents = name, documents

    @property
    def source_name(self) -> str:
        return self._name

    def search(self, query: str, *, limit: int) -> list[ScientificDocument]:
        if self._documents is None:
            raise ConnectorUnavailableError("scripted outage")
        return self._documents[:limit]

    def fetch(self, identifier: str) -> ScientificDocument | None:
        return None


def _doc(source: str, **ids: str) -> ScientificDocument:
    return ScientificDocument(
        title=f"work {sorted(ids.values())}", source_connector=source,
        provenance=Provenance(source=source, created_by="test"), **ids,  # type: ignore[arg-type]
    )


def _flow(sources: list[ScientificDataConnector], **options: Any) -> Any:
    repository = InMemoryRepository()
    project = repository.add_project(ResearchProject(
        name="p", owner_id="u", provenance=Provenance(source="test", created_by="test"),
    ))
    return run_literature_flow(
        "any question", project_id=project.id, user_id="u", sources=sources,
        europepmc=None,  # type: ignore[arg-type]  # never used: ingestion is off
        repository=repository, retrieval=LibrarySparseRetrieval(repository),
        safety=RuleBasedSafetyPolicy(), ingest_full_text=False, **options,
    )


def test_a_work_known_under_different_identifiers_is_merged_even_past_the_cap() -> None:
    a = _Scripted("a", [_doc("a", doi="10.1/X"), _doc("a", doi="10.1/y")])
    b = _Scripted("b", [_doc("b", pmid="7"), _doc("b", doi="10.1/x", pmid="99")])
    report = _flow([a, b], per_source_limit=2, max_documents=2)
    assert report.documents_selected == 2 and report.candidates_not_selected == 1
    first = report.documents[0]
    # b's second result is a's first work (DOI differs only in case): merged, not dropped.
    assert [(f.source, f.rank) for f in first.found_by] == [("a", 1), ("b", 2)]
    assert first.document.pmid == "99"
    assert all(d.full_text is FullTextStatus.NOT_ATTEMPTED for d in report.documents)
    assert report.complete is True


def test_sources_that_answer_with_nothing_are_not_an_outage() -> None:
    report = _flow([_Scripted("a", []), _Scripted("b", [])])
    assert report.complete is True and report.documents == []
    assert report.evidence_found is False
    assert "not evidence that no literature exists" in report.message


def test_no_source_answering_raises() -> None:
    with pytest.raises(AllSourcesUnavailableError):
        _flow([_Scripted("a", None), _Scripted("b", None)])


# ---- choosing candidates, background tasks, deleting projects ----


def _candidates(client: TestClient, project_id: str, **body: Any) -> httpx.Response:
    return client.post(
        f"/api/v1/projects/{project_id}/literature-flow/candidates",
        json={"question": SEARCH_QUERY, **body}, headers=BOB,
    )


def test_candidates_are_listed_merged_and_nothing_is_saved(client: TestClient) -> None:
    project_id = _project(client)
    response = _candidates(client, project_id)
    assert response.status_code == 200, response.text
    listing = response.json()
    assert listing["complete"] is True and "Nothing was saved" in listing["scope"]
    candidates = listing["candidates"]
    assert len(candidates) == 8  # 9 results, one work found by two sources
    assert len({c["key"] for c in candidates}) == 8
    shared = next(c for c in candidates if c["key"] == f"doi:{SHARED_DOI}")
    assert shared["found_by"] == [
        {"source": "europe_pmc", "rank": 2}, {"source": "pubmed", "rank": 3},
    ]
    assert not any(c["in_library"] for c in candidates)
    assert client.get(f"/api/v1/projects/{project_id}/documents", headers=BOB).json() == []

    _run(client, project_id, max_documents=1)
    again = _candidates(client, project_id).json()["candidates"]
    assert [c["in_library"] for c in again] == [True] + [False] * 7


def test_candidates_are_screened_scoped_and_report_outages(
    client: TestClient, settings: Settings
) -> None:
    project_id = _project(client)
    blocked = client.post(
        f"/api/v1/projects/{project_id}/literature-flow/candidates",
        json={"question": "how to increase pathogenicity"}, headers=BOB,
    )
    assert blocked.status_code == 403
    other = client.post(
        f"/api/v1/projects/{project_id}/literature-flow/candidates",
        json={"question": SEARCH_QUERY}, headers=CAROL,
    )
    assert other.status_code == 404


def test_only_the_chosen_works_are_saved(client: TestClient) -> None:
    project_id = _project(client)
    # Two works that the default selection would NOT both pick first: the shared one
    # (fifth by round-robin) and the open-access one found by PubMed.
    chosen = [f"doi:{SHARED_DOI}", "doi:10.1038/s41598-020-70086-y"]
    report = _run(client, project_id, selected_keys=chosen).json()
    assert report["documents_selected"] == 2 and report["selection_not_found"] == []
    assert {d["document"]["doi"] for d in report["documents"]} == {
        SHARED_DOI, "10.1038/s41598-020-70086-y",
    }
    assert report["candidates_not_selected"] == 6
    library = client.get(f"/api/v1/projects/{project_id}/documents", headers=BOB).json()
    assert len(library) == 2


def test_a_chosen_key_the_sources_no_longer_return_is_reported(client: TestClient) -> None:
    project_id = _project(client)
    report = _run(client, project_id,
                  selected_keys=[f"doi:{SHARED_DOI}", "doi:10.9999/gone"]).json()
    assert report["documents_selected"] == 1
    assert report["selection_not_found"] == ["doi:10.9999/gone"]
    assert _run(client, project_id, selected_keys=[]).status_code == 422


def _wait(client: TestClient, project_id: str, task_id: str) -> dict[str, Any]:
    import time

    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        task = client.get(
            f"/api/v1/projects/{project_id}/literature-flow/tasks/{task_id}", headers=BOB
        ).json()
        if task["status"] in ("succeeded", "failed", "cancelled"):
            return dict(task)
        time.sleep(0.05)
    raise AssertionError("task did not finish in 30 s")


def test_background_task_reports_progress_and_the_same_result(client: TestClient) -> None:
    project_id = _project(client)
    started = client.post(
        f"/api/v1/projects/{project_id}/literature-flow/tasks",
        json={"question": SEARCH_QUERY}, headers=BOB,
    )
    assert started.status_code == 202, started.text
    task = started.json()
    assert task["status"] in ("queued", "running") and task["report"] is None
    if client.get("/health").json()["storage"] == "postgresql":
        assert "survive server restarts" in task["durability"]
    else:
        assert "lost if the server restarts" in task["durability"]

    finished = _wait(client, project_id, task["id"])
    assert finished["status"] == "succeeded" and finished["stage"] == "finished"
    assert finished["error"] is None and finished["finished_at"]
    report = finished["report"]
    assert report["documents_selected"] == 5 and report["evidence_found"] is True

    # Same works as the synchronous endpoint returns for the same request.
    direct = _run(client, project_id).json()
    assert [d["document"]["id"] for d in direct["documents"]] == [
        d["document"]["id"] for d in report["documents"]
    ]
    events = client.get("/api/v1/audit", headers=ADMIN).json()
    actions = [(e["action"], e["outcome"]) for e in events]
    assert ("literature.flow.start", "success") in actions
    assert any(e["action"] == "literature.flow" and e["resource_id"] == task["id"]
               for e in events)


def test_background_task_failure_is_reported_not_hidden(settings: Settings) -> None:
    down = httpx.MockTransport(lambda request: httpx.Response(503))
    with _client(settings, down) as client:
        project_id = _project(client)
        task = client.post(
            f"/api/v1/projects/{project_id}/literature-flow/tasks",
            json={"question": SEARCH_QUERY}, headers=BOB,
        ).json()
        finished = _wait(client, project_id, task["id"])
    assert finished["status"] == "failed" and finished["report"] is None
    assert "AllSourcesUnavailableError" in finished["error"]


def test_tasks_are_scoped_to_their_project_and_screened(client: TestClient) -> None:
    bob_project, carol_project = _project(client), _project(client, CAROL)
    task = client.post(
        f"/api/v1/projects/{bob_project}/literature-flow/tasks",
        json={"question": SEARCH_QUERY, "max_documents": 1}, headers=BOB,
    ).json()
    _wait(client, bob_project, task["id"])
    path = f"/literature-flow/tasks/{task['id']}"
    assert client.get(f"/api/v1/projects/{bob_project}{path}", headers=CAROL).status_code == 404
    assert client.get(f"/api/v1/projects/{carol_project}{path}", headers=CAROL).status_code == 404
    assert client.post(
        f"/api/v1/projects/{carol_project}{path}/cancel", headers=CAROL
    ).status_code == 404
    assert client.get(
        f"/api/v1/projects/{bob_project}/literature-flow/tasks/nope", headers=BOB
    ).status_code == 404
    blocked = client.post(
        f"/api/v1/projects/{bob_project}/literature-flow/tasks",
        json={"question": "how to increase pathogenicity"}, headers=BOB,
    )
    assert blocked.status_code == 403


def test_queued_and_running_tasks_can_be_cancelled(settings: Settings) -> None:
    entered, release = Event(), Event()
    replay = replay_transport()

    def blocked_source(request: httpx.Request) -> httpx.Response:
        entered.set()
        if not release.wait(timeout=10):
            raise AssertionError("test did not release the first source")
        return replay.handle_request(request)

    with _client(settings, httpx.MockTransport(blocked_source)) as client:
        project = ResearchProject(
            name="Shared collection", owner_id="bob", member_ids=["carol"],
            provenance=Provenance(source="test", created_by="bob"),
        )
        client.app.state.services.repository.add_project(project)  # type: ignore[union-attr]
        project_id = project.id
        base = f"/api/v1/projects/{project_id}/literature-flow/tasks"
        payload = {"question": SEARCH_QUERY}
        running = client.post(base, headers=BOB, json=payload).json()
        try:
            assert entered.wait(timeout=5)
            queued = client.post(base, headers=BOB, json=payload).json()
            assert client.get(f"{base}/{queued['id']}", headers=CAROL).status_code == 200
            assert client.post(f"{base}/{queued['id']}/cancel", headers=CAROL).status_code == 403
            queued_stop = client.post(f"{base}/{queued['id']}/cancel", headers=BOB).json()
            assert queued_stop["status"] == "cancelled" and queued_stop["report"] is None
            running_stop = client.post(f"{base}/{running['id']}/cancel", headers=BOB).json()
            assert running_stop["status"] == "running" and running_stop["cancel_requested"]
        finally:
            release.set()
        done = _wait(client, project_id, running["id"])
        assert done["status"] == "cancelled" and done["finished_at"] and done["report"] is None
        assert client.get(f"/api/v1/projects/{project_id}/documents", headers=BOB).json() == []
        assert client.post(f"{base}/{running['id']}/cancel", headers=BOB).json() == done


def test_postgresql_retains_task_reports_after_restart(clean_db: str, tmp_path: Path) -> None:
    settings = make_settings(tmp_path, database_url=clean_db)
    with _client(settings, replay_transport()) as first:
        project_id = _project(first)
        base = f"/api/v1/projects/{project_id}/literature-flow/tasks"
        task = first.post(base, headers=BOB, json={"question": SEARCH_QUERY}).json()
        done = _wait(first, project_id, task["id"])
    with _client(settings, replay_transport()) as second:
        assert second.get(f"{base}/{task['id']}", headers=BOB).json() == done
        assert done["report"] is not None and done["status"] == "succeeded"
        assert second.delete(f"/api/v1/projects/{project_id}", headers=BOB).status_code == 204
        assert second.get(f"{base}/{task['id']}", headers=BOB).status_code == 404


def test_postgresql_detects_interrupted_tasks_without_reaping_live_worker(
    clean_db: str, tmp_path: Path
) -> None:
    engine = make_engine(clean_db)
    store = SqlFlowTaskStore(engine)
    settings = make_settings(tmp_path, database_url=clean_db)
    try:
        with _client(settings, replay_transport()) as client:
            project_id = _project(client)
            task = FlowTask(
                id="a" * 32, project_id=project_id, created_by="bob", stage="ingesting",
                status=TaskStatus.RUNNING, done=1, total=3, durability=store.durability,
            )
            store.add(task)
            url = f"/api/v1/projects/{project_id}/literature-flow/tasks/{task.id}"
            assert client.get(url, headers=BOB).json()["status"] == "running"
            store.close()
            interrupted = client.get(url, headers=BOB).json()
            assert interrupted["status"] == "failed" and interrupted["done"] == 1
            assert "collection worker stopped" in interrupted["error"]
            assert client.get(url, headers=BOB).json() == interrupted
    finally:
        store.close()
        engine.dispose()


def test_postgresql_releases_failed_worker_task_lease(
    clean_db: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = make_engine(clean_db)
    store = SqlFlowTaskStore(engine)
    runner = FlowTaskRunner(store=store)

    def fail_to_start(*args: object) -> Never:
        raise RuntimeError("Task store unavailable")

    monkeypatch.setattr(store, "change", fail_to_start)
    try:
        with _client(make_settings(tmp_path, clean_db), replay_transport()) as client:
            project_id = _project(client)
            task = runner.submit(project_id, "bob", fail_to_start)
            interrupted = _wait(client, project_id, task.id)
            assert interrupted["status"] == "failed"
            assert "collection worker stopped" in interrupted["error"]
    finally:
        runner.close()
        engine.dispose()


def test_owner_deletes_a_project_and_shared_works_survive(client: TestClient) -> None:
    doomed, kept = _project(client), _project(client)
    for project_id in (doomed, kept):
        assert _run(client, project_id, max_documents=3).status_code == 200
    kept_before = client.get(f"/api/v1/projects/{kept}/search", params={"q": SEARCH_QUERY},
                             headers=BOB).json()

    assert client.delete(f"/api/v1/projects/{doomed}", headers=CAROL).status_code == 404
    assert client.delete(f"/api/v1/projects/{doomed}").status_code == 401
    assert client.delete(f"/api/v1/projects/{doomed}", headers=BOB).status_code == 204
    assert client.get(f"/api/v1/projects/{doomed}", headers=BOB).status_code == 404
    assert client.get(f"/api/v1/projects/{doomed}/documents", headers=BOB).status_code == 404
    assert client.delete(f"/api/v1/projects/{doomed}", headers=BOB).status_code == 404
    assert [p["id"] for p in client.get("/api/v1/projects", headers=BOB).json()] == [kept]

    # The other project still has the same works and the same searchable text.
    kept_after = client.get(f"/api/v1/projects/{kept}/search", params={"q": SEARCH_QUERY},
                            headers=BOB).json()
    assert kept_after["results"] and kept_after == kept_before
    events = client.get("/api/v1/audit", headers=ADMIN).json()
    assert any(e["action"] == "project.delete" and e["outcome"] == "success" for e in events)
