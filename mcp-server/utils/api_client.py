import os
import time
import requests
from functools import lru_cache
from typing import Dict
from config import Config


class GitAlertsAPIClient:
    def __init__(self) -> None:
        self.base_url = Config.get_env("GITALERTS_API_BASE_URL")
        self.username = Config.get_env("GITALERTS_USERNAME")
        self.password = Config.get_env("GITALERTS_PASSWORD")

        self.access_token = None
        self.access_token_expiry = 0

    def _login(self):
        response = requests.post(
            url=f"{self.base_url}/api/token/",
            json={"username": self.username, "password": self.password},
            timeout=10,
        )
        response.raise_for_status()
        data = response.json()

        self.access_token = data["access"]
        self.access_token_expiry = time.time() + (24 * 60 * 60)

    def _get_token(self):
        if not self.access_token or time.time() >= self.access_token_expiry:
            self._login()
        return self.access_token

    def _send(self, method: str, path: str, **kwargs):
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self._get_token()}",
        }
        return requests.request(
            method=method,
            url=f"{self.base_url}{path}",
            headers=headers,
            timeout=15,
            **kwargs,
        )

    def request(self, method: str, path: str, **kwargs):
        response = self._send(method, path, **kwargs)

        # The client is shared between tool calls, so a cached token can be
        # rejected before its assumed expiry (for example after the API was
        # redeployed with a new signing key). Log in again and retry once.
        if response.status_code == 401:
            self.access_token = None
            response = self._send(method, path, **kwargs)

        response.raise_for_status()

        if response.status_code == 204 or not response.content:
            return None

        return response.json()


@lru_cache(maxsize=1)
def get_client() -> GitAlertsAPIClient:
    """Return the one client shared by every tool, so they share one login"""
    return GitAlertsAPIClient()
