import httpx
import pytest

from plan_chat.graph.client import GRAPH_BASE_URL, GraphClient, GraphError


class _StaticToken:
    def get_token(self) -> str:
        return "test-token"


def _client(handler) -> GraphClient:
    return GraphClient(_StaticToken(), http_client=httpx.Client(transport=httpx.MockTransport(handler)))


def test_list_tasks_follows_every_page():
    def handler(request: httpx.Request) -> httpx.Response:
        if "skip" not in str(request.url):
            assert request.url.params["$expand"] == "checklistItems"
            return httpx.Response(
                200, json={"value": [{"id": "1"}], "@odata.nextLink": f"{GRAPH_BASE_URL}/me/todo/lists/L/tasks?skip=1"}
            )
        return httpx.Response(200, json={"value": [{"id": "2"}]})

    tasks = _client(handler).list_tasks("L", expand_steps=True)
    assert [t["id"] for t in tasks] == ["1", "2"]


def test_refuses_to_send_token_to_a_foreign_next_link():
    seen_hosts = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_hosts.append(request.url.host)
        return httpx.Response(200, json={"value": [], "@odata.nextLink": "https://evil.example.com/steal"})

    with pytest.raises(GraphError):
        _client(handler).list_task_lists()
    assert seen_hosts == ["graph.microsoft.com"]


def test_http_errors_become_graph_errors():
    client = _client(lambda request: httpx.Response(403, json={"error": {"code": "Forbidden"}}))
    with pytest.raises(GraphError):
        client.list_task_lists()
