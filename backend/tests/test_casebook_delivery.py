"""Opt-in local PostgreSQL/Ollama replay. Never construct a paid provider."""
import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic_ai.messages import ModelResponse, ToolCallPart, ToolReturnPart
from pydantic_ai.models import override_allow_model_requests
from sqlalchemy import create_engine, text

from folio.agent_runtime.request_budget import RequestBudget
from folio.agent_runtime.runtime_service import AgentRuntimeService, RuntimeResourceLimits
from folio.auth import LocalWorkspaceAuth
from folio.main import create_app
from folio.retrieval_worker import RetrievalWorker
from tests import test_online_agent_cases as suite
from tests.db import migrate


@pytest.mark.skipif(os.getenv("FOLIO_TEST_CASEBOOK_DELIVERY") != "1", reason="opt-in local delivery replay")
@pytest.mark.parametrize("database", ["postgresql"], indirect=True)
def test_delivery_30_three_mode_journeys(database, monkeypatch, tmp_path):
    limits = RuntimeResourceLimits.from_environment()
    assert limits == RuntimeResourceLimits(192000, 56, 80, 35)
    budget = RequestBudget(limits.max_total_tokens, int(os.environ["FOLIO_RUNTIME_OUTPUT_TOKENS"]),
                           int(os.environ["FOLIO_RUNTIME_TOKEN_MARGIN"]))
    assert budget == RequestBudget(192000, 128000, 512)
    assert os.environ["FOLIO_OLLAMA_URL"] == "http://127.0.0.1:11434"
    migrate(database)
    engine = create_engine(database, hide_parameters=True)
    worker = RetrievalWorker(engine)
    selected = {}
    runtime = AgentRuntimeService(engine, model_factory=lambda: selected["model"],
                                  counter_factory=suite.LocalCounter, budget=budget, resource_limits=limits)
    token = uuid4().hex
    app = create_app(database, app_mode="workspace", local_auth=LocalWorkspaceAuth(uuid4(), token),
                     agent_runtime=runtime)
    indexed = []
    hits = []

    def drain_jobs():
        # 只推进本测试 schema 的排队时刻，领取、租约、分块、向量及发布走真实 Worker。
        with engine.begin() as db:
            db.execute(text("UPDATE index_jobs SET not_before=clock_timestamp() WHERE status='queued'"))
        while (status := worker.run_once()) is not None:
            assert status in {"succeeded", "cleanup_succeeded", "superseded"}
            if status == "succeeded":
                indexed.append(status)

    class DeliveryModel(suite.CaseModel):
        def _request(self, messages, settings, parameters):
            if self.mode == "research":
                results = [p.content for m in messages for p in m.parts
                           if isinstance(p, ToolReturnPart) and p.tool_name == "search_semantic"]
                if not results:
                    return ModelResponse([ToolCallPart("search_semantic", {"query": self.title})])
                result, = results
                assert result["mode"] == "semantic"
                assert {item["page_id"] for item in result["candidates"]} == {self.source_id}
                hits.append(self.source_id)
            return super()._request(messages, settings, parameters)

    real_run = suite.run

    def indexed_run(*args, **kwargs):
        drain_jobs()
        return real_run(*args, **kwargs)

    monkeypatch.setattr(suite, "run", indexed_run)
    monkeypatch.setattr(suite, "CaseModel", DeliveryModel)
    try:
        with override_allow_model_requests(False), TestClient(
            app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000),
            headers={"Authorization": f"Bearer {token}"},
        ) as client:
            report = suite.run_batch((client, selected), suite.CASES, tmp_path)
            drain_jobs()
            assert len(report["cases"]) == len(set(hits)) == 30
            assert all(row["outcome"] == "passed" for row in report["cases"])
            assert len({row[mode]["run_id"] for row in report["cases"]
                        for mode in ("research", "editing", "curator")}) == 90
            with engine.connect() as db:
                assert db.scalar(text("SELECT count(*) FROM page_index_states "
                                      "WHERE active_generation_id IS NOT NULL")) == 60
            print(f"30 semantic hits, 90 runs, 60 active pages, {len(indexed)} index activations")
    finally:
        engine.dispose()
