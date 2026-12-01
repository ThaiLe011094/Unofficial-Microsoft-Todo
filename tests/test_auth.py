import pytest
import requests

from plan_chat.graph.auth import GraphAuthenticator, SignInCancelled, SignInRequired
from plan_chat.graph.client import GraphTransientError


class FakeMsalApp:
    """Stands in for msal.PublicClientApplication."""

    def __init__(self):
        self.accounts = [
            {"home_account_id": "oid-a.tid", "local_account_id": "oid-a", "realm": "tid", "username": "a@example.com"},
            {"home_account_id": "oid-b.tid", "local_account_id": "oid-b", "realm": "tid", "username": "b@example.com"},
        ]
        self.silent_results: dict[str, dict | None] = {}
        self.silent_error: Exception | None = None
        self.device_flow_result: dict = {}

    def get_accounts(self):
        return list(self.accounts)

    def acquire_token_silent(self, scopes, account):
        if self.silent_error:
            raise self.silent_error
        return self.silent_results.get(account["home_account_id"])

    def initiate_device_flow(self, scopes):
        return {"user_code": "ABCD1234", "verification_uri": "https://login.microsoft.com/device", "expires_at": 9e9}

    def acquire_token_by_device_flow(self, flow):
        return self.device_flow_result

    def remove_account(self, account):
        self.accounts.remove(account)


@pytest.fixture
def auth(tmp_path, monkeypatch):
    # The real client contacts Microsoft on construction; unit tests stay offline.
    monkeypatch.setattr("plan_chat.graph.auth.msal.PublicClientApplication", lambda *args, **kwargs: FakeMsalApp())
    return GraphAuthenticator(token_cache_path=tmp_path / "token_cache.bin")


def test_tokens_are_per_account(auth):
    auth.app.silent_results = {"oid-a.tid": {"access_token": "token-a"}, "oid-b.tid": {"access_token": "token-b"}}
    assert auth.for_account("oid-a.tid").get_token() == "token-a"
    assert auth.for_account("oid-b.tid").get_token() == "token-b"


def test_expired_sign_in_asks_to_sign_in_again_instead_of_prompting(auth):
    with pytest.raises(SignInRequired, match="a@example.com"):
        auth.for_account("oid-a.tid").get_token()


def test_offline_token_refresh_is_a_transient_error(auth):
    auth.app.silent_error = requests.ConnectionError("network down")
    with pytest.raises(GraphTransientError):
        auth.token_for("oid-a.tid")


def test_finish_sign_in_identifies_who_signed_in(auth):
    auth.app.device_flow_result = {
        "access_token": "x",
        "id_token_claims": {"oid": "oid-b", "tid": "tid", "name": "Bee", "preferred_username": "b@example.com"},
    }
    flow = auth.start_sign_in()
    assert auth.finish_sign_in(flow) == "oid-b.tid"
    assert auth.account_label("oid-b.tid") == ("Bee", "b@example.com")


def test_cancelled_sign_in(auth):
    flow = auth.start_sign_in()
    auth.cancel_sign_in(flow)
    auth.app.device_flow_result = {"error": "authorization_declined"}
    with pytest.raises(SignInCancelled):
        auth.finish_sign_in(flow)


def test_sign_out_removes_only_that_account(auth):
    auth.sign_out("oid-a.tid")
    assert [a["home_account_id"] for a in auth.accounts()] == ["oid-b.tid"]
    assert auth.account_label("oid-a.tid") is None
