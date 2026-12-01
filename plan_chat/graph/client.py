import time
from typing import Protocol

import httpx

GRAPH_BASE_URL = "https://graph.microsoft.com/v1.0"


class TokenProvider(Protocol):
    def get_token(self) -> str: ...


class GraphError(Exception):
    pass


class GraphNotFoundError(GraphError):
    pass


class GraphConflictError(GraphError):
    """Raised on 412/428 - the local etag is stale, something changed remotely."""


class GraphTransientError(GraphError):
    """Raised on 429/5xx after retries are exhausted."""


_MAX_ATTEMPTS = 4


class GraphClient:
    def __init__(
        self,
        token_provider: TokenProvider,
        timeout: float = 30.0,
        http_client: httpx.Client | None = None,
    ):
        self.token_provider = token_provider
        self._http = http_client or httpx.Client(timeout=timeout)

    def close(self) -> None:
        self._http.close()

    def _url(self, path_or_url: str) -> str:
        if path_or_url.startswith("https://"):
            # Only ever follow server-provided links back to Graph itself, so the bearer
            # token can't be sent to any other host.
            if not path_or_url.startswith(GRAPH_BASE_URL + "/"):
                raise GraphError(f"Refusing to follow a link outside Microsoft Graph: {path_or_url}")
            return path_or_url
        return f"{GRAPH_BASE_URL}{path_or_url}"

    def _request(
        self,
        method: str,
        path: str,
        json: dict | None = None,
        etag: str | None = None,
        params: dict | None = None,
    ) -> httpx.Response:
        url = self._url(path)
        headers = {"Authorization": f"Bearer {self.token_provider.get_token()}"}
        if etag:
            headers["If-Match"] = etag

        last_exc: Exception | None = None
        for attempt in range(1, _MAX_ATTEMPTS + 1):
            try:
                response = self._http.request(method, url, headers=headers, json=json, params=params)
            except httpx.TransportError as exc:
                last_exc = exc
                time.sleep(min(2**attempt, 10))
                continue

            if response.status_code == 404:
                raise GraphNotFoundError(f"{method} {path}: not found")
            if response.status_code in (412, 428):
                raise GraphConflictError(f"{method} {path}: etag conflict")
            if response.status_code == 429 or response.status_code >= 500:
                retry_after = float(response.headers.get("Retry-After", min(2**attempt, 10)))
                if attempt < _MAX_ATTEMPTS:
                    time.sleep(retry_after)
                    continue
                raise GraphTransientError(f"{method} {path}: {response.status_code} after {attempt} attempts")
            if response.is_error:
                raise GraphError(f"{method} {path}: {response.status_code} {response.text[:300]}")
            return response

        raise GraphTransientError(f"{method} {path}: network error after retries: {last_exc}")

    def _get_all(self, path: str, params: dict | None = None) -> list[dict]:
        """GET every page of a collection by following @odata.nextLink (Graph returns at
        most a page at a time - e.g. 50 tasks - even when a list holds hundreds)."""
        items: list[dict] = []
        next_url: str | None = path
        next_params = params
        while next_url:
            body = self._request("GET", next_url, params=next_params).json()
            items.extend(body.get("value", []))
            next_url = body.get("@odata.nextLink")
            next_params = None  # nextLink already carries the query string
        return items

    # -- Lists -------------------------------------------------------------------------

    def list_task_lists(self) -> list[dict]:
        return self._get_all("/me/todo/lists")

    def create_task_list(self, name: str) -> dict:
        return self._request("POST", "/me/todo/lists", json={"displayName": name}).json()

    def update_task_list(self, list_id: str, name: str) -> dict:
        return self._request("PATCH", f"/me/todo/lists/{list_id}", json={"displayName": name}).json()

    def delete_task_list(self, list_id: str) -> None:
        self._request("DELETE", f"/me/todo/lists/{list_id}")

    # -- Tasks -------------------------------------------------------------------------

    def list_tasks(self, list_id: str, expand_steps: bool = False) -> list[dict]:
        params = {"$expand": "checklistItems"} if expand_steps else None
        return self._get_all(f"/me/todo/lists/{list_id}/tasks", params=params)

    def create_task(self, list_id: str, payload: dict) -> dict:
        return self._request("POST", f"/me/todo/lists/{list_id}/tasks", json=payload).json()

    def get_task(self, list_id: str, task_id: str) -> dict:
        return self._request("GET", f"/me/todo/lists/{list_id}/tasks/{task_id}").json()

    def update_task(self, list_id: str, task_id: str, payload: dict, etag: str | None = None) -> dict:
        return self._request("PATCH", f"/me/todo/lists/{list_id}/tasks/{task_id}", json=payload, etag=etag).json()

    def delete_task(self, list_id: str, task_id: str) -> None:
        self._request("DELETE", f"/me/todo/lists/{list_id}/tasks/{task_id}")

    # -- Steps (checklistItems) ----------------------------------------------------------

    def list_checklist_items(self, list_id: str, task_id: str) -> list[dict]:
        return self._get_all(f"/me/todo/lists/{list_id}/tasks/{task_id}/checklistItems")

    def create_checklist_item(self, list_id: str, task_id: str, display_name: str, is_checked: bool = False) -> dict:
        return self._request(
            "POST",
            f"/me/todo/lists/{list_id}/tasks/{task_id}/checklistItems",
            json={"displayName": display_name, "isChecked": is_checked},
        ).json()

    def update_checklist_item(self, list_id: str, task_id: str, item_id: str, payload: dict) -> dict:
        # checklistItem has no @odata.etag, so there's no etag/If-Match support here.
        return self._request(
            "PATCH", f"/me/todo/lists/{list_id}/tasks/{task_id}/checklistItems/{item_id}", json=payload
        ).json()

    def delete_checklist_item(self, list_id: str, task_id: str, item_id: str) -> None:
        self._request("DELETE", f"/me/todo/lists/{list_id}/tasks/{task_id}/checklistItems/{item_id}")
