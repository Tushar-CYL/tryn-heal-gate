"""
Elasticsearch connectivity + index template tests.
Verifies the 2 index templates from doc §15.2.
"""

import os
import time
import pytest
from elasticsearch import Elasticsearch

ES_URL = os.environ.get("ELASTICSEARCH_URL", "https://127.0.0.1:9200")
ES_USER = os.environ.get("ELASTICSEARCH_USERNAME", "elastic")
ES_PASSWORD = os.environ.get(
    "ELASTICSEARCH_PASSWORD", os.environ.get("ELASTIC_PASSWORD", "tryn_dev_es_password_change_me")
)
ES_VERIFY = os.environ.get("ELASTICSEARCH_VERIFY_CERTS", "false").lower() == "true"
EXPECTED_TEMPLATES = ["tryn-gate", "tryn-heal"]


@pytest.fixture
def client():
    # Phase 8: ES requires HTTPS + basic auth. The dev cert is self-signed, so
    # verify_certs is off by default (override via ELASTICSEARCH_VERIFY_CERTS).
    # ES cluster can take 15s+ on first warm-up + index-template work.
    kwargs = {"request_timeout": 30}
    if ES_URL.startswith("https"):
        kwargs["basic_auth"] = (ES_USER, ES_PASSWORD)
        kwargs["verify_certs"] = ES_VERIFY
    return Elasticsearch(ES_URL, **kwargs)


def test_elasticsearch_cluster_health(client):
    health = client.cluster.health()
    assert health["status"] in ("green", "yellow"), f"cluster status: {health['status']}"


@pytest.mark.parametrize("name", EXPECTED_TEMPLATES)
def test_index_template_exists(client, name):
    resp = client.indices.get_index_template(name=name)
    assert "index_templates" in resp
    found = [t for t in resp["index_templates"] if t["name"] == name]
    assert found, f"index template {name!r} not found"


@pytest.mark.parametrize("name", EXPECTED_TEMPLATES)
def test_index_template_has_correct_patterns(client, name):
    resp = client.indices.get_index_template(name=name)
    found = next(t for t in resp["index_templates"] if t["name"] == name)
    patterns = found["index_template"]["index_patterns"]
    assert any(p.startswith("tryn-") for p in patterns), f"{name}: unexpected patterns {patterns}"


def test_index_doc_and_search_roundtrip(client):
    """Insert a doc into a tryn-gate-* index, search for it back."""
    index_name = f"tryn-gate-test-{int(time.time())}"
    doc = {
        "request_id": "00000000-0000-0000-0000-000000000001",
        "agent_id":   "00000000-0000-0000-0000-000000000002",
        "resource":   "test-resource",
        "action":     "read",
        "decision":   "approve",
        "risk_score": 0.1,
        "created_at": "2026-07-31T00:00:00Z",
    }

    client.index(index=index_name, document=doc, refresh="wait_for")
    try:
        # Search
        resp = client.search(
            index=index_name,
            query={"term": {"decision": "approve"}},
        )
        hits = resp["hits"]["hits"]
        assert len(hits) == 1
        assert hits[0]["_source"]["resource"] == "test-resource"
    finally:
        client.indices.delete(index=index_name)
