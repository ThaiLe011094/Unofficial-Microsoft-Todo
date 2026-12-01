import logging
import os
import threading
from pathlib import Path

import msal
import requests

from plan_chat.config import GRAPH_AUTHORITY, GRAPH_CLIENT_ID, GRAPH_SCOPES, TOKEN_CACHE_PATH
from plan_chat.graph.client import GraphTransientError

logger = logging.getLogger(__name__)


class GraphAuthError(Exception):
    pass


class SignInCancelled(GraphAuthError):
    pass


class SignInRequired(GraphAuthError):
    """The cached sign-in for an account no longer works; the user has to sign in again."""


class GraphAuthenticator:
    """App-wide Microsoft sign-in: one MSAL client and one token cache shared by every
    signed-in account. Anything acting for a specific account goes through for_account(),
    so the account it acts as can't change underneath it when the user switches accounts."""

    def __init__(
        self,
        client_id: str = GRAPH_CLIENT_ID,
        authority: str = GRAPH_AUTHORITY,
        scopes: list[str] = GRAPH_SCOPES,
        token_cache_path: Path = TOKEN_CACHE_PATH,
    ):
        if not client_id:
            raise GraphAuthError(
                "No GRAPH_CLIENT_ID configured (and the default was explicitly cleared). "
                "Set the GRAPH_CLIENT_ID environment variable to a public client id."
            )
        self.scopes = scopes
        self.token_cache_path = token_cache_path
        self._cache_lock = threading.RLock()
        self.cache = self._load_cache()
        self.app = msal.PublicClientApplication(client_id, authority=authority, token_cache=self.cache)
        self._claims: dict[str, dict] = {}  # account id -> latest id token claims (display name)

    def _load_cache(self) -> msal.SerializableTokenCache:
        cache = msal.SerializableTokenCache()
        if self.token_cache_path.exists():
            cache.deserialize(self.token_cache_path.read_text())
        return cache

    def _save_cache(self) -> None:
        with self._cache_lock:
            if self.cache.has_state_changed:
                # The cache holds refresh tokens, so keep it readable by this user only.
                fd = os.open(self.token_cache_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "w") as f:
                    f.write(self.cache.serialize())
                os.chmod(self.token_cache_path, 0o600)

    # -- Accounts ----------------------------------------------------------------------

    def accounts(self) -> list[dict]:
        return self.app.get_accounts()

    def find_account(self, account_id: str) -> dict | None:
        return next((a for a in self.app.get_accounts() if a.get("home_account_id") == account_id), None)

    def account_label(self, account_id: str) -> tuple[str, str] | None:
        """(display name, sign-in name) for showing in the UI."""
        account = self.find_account(account_id)
        if account is None:
            return None
        username = account.get("username") or ""
        name = self._claims.get(account_id, {}).get("name") or username
        return name, username

    def _remember_claims(self, account_id: str, result: dict) -> None:
        if result.get("id_token_claims"):
            self._claims[account_id] = result["id_token_claims"]

    def _account_id_for(self, result: dict) -> str:
        claims = result.get("id_token_claims") or {}
        accounts = self.app.get_accounts()
        for account in accounts:
            if account.get("local_account_id") == claims.get("oid") and account.get("realm") == claims.get("tid"):
                return account["home_account_id"]
        username = (claims.get("preferred_username") or "").lower()
        for account in accounts:
            if username and (account.get("username") or "").lower() == username:
                return account["home_account_id"]
        raise GraphAuthError("Signed in, but the account wasn't found in the token cache.")

    # -- Interactive sign-in (device code) -------------------------------------------------

    def start_sign_in(self) -> dict:
        """Begin a device-code sign-in. Show the returned flow's user_code and
        verification_uri to the user, then call finish_sign_in(flow)."""
        flow = self.app.initiate_device_flow(scopes=self.scopes)
        if "user_code" not in flow:
            raise GraphAuthError(f"Could not start sign-in: {flow.get('error_description', flow)}")
        return flow

    def finish_sign_in(self, flow: dict) -> str:
        """Block until the user completes the sign-in in their browser; returns the id of the
        account they signed in with. cancel_sign_in(flow) from another thread aborts it."""
        result = self.app.acquire_token_by_device_flow(flow)
        self._save_cache()
        if "access_token" not in result:
            if flow.get("expires_at") == 0:
                raise SignInCancelled("Sign-in was cancelled.")
            raise GraphAuthError(result.get("error_description") or "Sign-in didn't complete.")
        account_id = self._account_id_for(result)
        self._remember_claims(account_id, result)
        return account_id

    @staticmethod
    def cancel_sign_in(flow: dict) -> None:
        flow["expires_at"] = 0  # MSAL's documented way to stop the polling loop

    def sign_out(self, account_id: str) -> None:
        account = self.find_account(account_id)
        if account is not None:
            self.app.remove_account(account)
            self._save_cache()
        self._claims.pop(account_id, None)

    # -- Tokens ---------------------------------------------------------------------------

    def silent_token(self, account_id: str) -> str | None:
        """An access token if the cached sign-in still works, without ever prompting."""
        account = self.find_account(account_id)
        try:
            result = self.app.acquire_token_silent(self.scopes, account=account) if account else None
        except requests.RequestException as exc:  # offline while the access token needs refreshing
            raise GraphTransientError(f"Couldn't reach Microsoft sign-in: {exc}") from exc
        self._save_cache()
        if not result or "access_token" not in result:
            return None
        self._remember_claims(account_id, result)
        return result["access_token"]

    def token_for(self, account_id: str) -> str:
        token = self.silent_token(account_id)
        if token is None:
            label = self.account_label(account_id)
            who = f" for {label[1]}" if label else ""
            raise SignInRequired(f"Your Microsoft sign-in{who} has expired. Sign in again to keep syncing.")
        return token

    def for_account(self, account_id: str) -> "AccountTokenProvider":
        return AccountTokenProvider(self, account_id)


class AccountTokenProvider:
    """Supplies tokens for exactly one account - what a session's GraphClient is built with."""

    def __init__(self, authenticator: GraphAuthenticator, account_id: str):
        self.authenticator = authenticator
        self.account_id = account_id

    def get_token(self) -> str:
        return self.authenticator.token_for(self.account_id)
