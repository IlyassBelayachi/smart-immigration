import asyncio

import pytest

pytest.importorskip("mcp")

from smart_immigration.mcp_server import build_server  # noqa: E402


def _client():
    try:
        from mcp.client import Client
    except ImportError:  # SDK MCP 1.x : pas de client en memoire, on teste les fonctions directement
        pytest.skip("client MCP en memoire indisponible (mcp 1.x)")
    return Client


def call(name, arguments):
    Client = _client()

    async def run():
        async with Client(build_server()) as client:
            return await client.call_tool(name, arguments)

    return asyncio.run(run())


def structured(result):
    return result.structured_content if hasattr(result, "structured_content") else result.structuredContent


def test_exposes_only_read_only_tools():
    Client = _client()

    async def run():
        async with Client(build_server()) as client:
            return {t.name for t in (await client.list_tools()).tools}

    names = asyncio.run(run())
    assert names == {"search_rules", "list_coverage", "assess_study_permit_ca", "get_checklist"}
    assert not any(w in " ".join(names) for w in ("register", "login", "identity", "create", "decide"))


def test_search_rules_answers_with_sources_and_verdict():
    data = structured(call("search_rules", {"question": "What is the Blue Card salary threshold in Germany?", "country": "DE"}))
    assert data["response"]["answered"] and data["verdict"]["status"] in {"ok", "review"}
    assert data["response"]["evidence"][0]["country"] == "DE"


def test_search_rules_abstains_for_other_country():
    data = structured(call("search_rules", {"question": "What is the Blue Card salary threshold in Germany?", "country": "ES"}))
    assert data["response"]["answered"] is False


def test_coverage_lists_all_countries():
    data = structured(call("list_coverage", {}))
    data = data.get("result", data)
    assert {"CA", "DE", "ES", "IT", "FR", "US", "SCHENGEN"} <= set(data)


def test_checklist_empty_profile_is_unknown_not_guessed():
    data = structured(call("get_checklist", {"profile": {}}))
    assert data["items"] and all(item["status"] != "declared" for item in data["items"])


def test_functions_work_without_a_client():
    from smart_immigration.mcp_server import list_coverage, search_rules

    r = search_rules("What is the Blue Card salary threshold in Germany?", "DE")
    assert r.response.answered and r.verdict.status in {"ok", "review"}
    assert "IT" in list_coverage()
