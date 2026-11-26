"""Per-provider Proxy Router enforcing DIRECT, STATIC_PINNED_PROXY, and PROXY_POOL isolation."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import httpx

from app.core.database import DatabaseManager
from app.core.models import ProxyPolicy
from app.core.security import SecretRedactor, SecretVault

logger = logging.getLogger("omniai.network.proxy")


class ProxyConfigError(RuntimeError):
    """Raised when a provider's proxy profile is missing or invalid."""


@dataclass(slots=True)
class BuiltProxyClient:
    """An isolated httpx.AsyncClient bound to one provider and proxy node."""

    provider_id: str
    proxy_profile_id: str | None
    proxy_policy: ProxyPolicy
    node_index: int
    scheme: str
    expected_country: str | None
    expected_ip_cidr: str | None
    client: httpx.AsyncClient


def _extract_user_pass(secret_raw: str | None) -> tuple[str | None, str | None]:
    if not secret_raw:
        return None, None
    stripped = secret_raw.strip()
    if stripped.startswith("{"):
        try:
            obj = json.loads(stripped)
            if isinstance(obj, dict):
                user = obj.get("username") or obj.get("user")
                pwd = obj.get("password") or obj.get("pass")
                return (str(user) if user else None, str(pwd) if pwd else None)
        except json.JSONDecodeError:
            pass
    if ":" in stripped:
        user, pwd = stripped.split(":", 1)
        return user, pwd
    return None, stripped


def build_proxy_url(
    *,
    scheme: str | None,
    host: str | None,
    port: int | None,
    credential_ref: str | None,
    vault: SecretVault,
    redactor: SecretRedactor,
) -> str | None:
    """Assemble a proxy URI using remote DNS socks5h:// and vault credentials."""
    if not scheme or scheme == "none":
        return None
    if scheme == "socks5":
        raise ProxyConfigError("Plain socks5:// without remote DNS is forbidden; use socks5h://.")
    if scheme not in {"socks5h", "http", "https"}:
        raise ProxyConfigError(f"Unsupported proxy scheme {scheme!r}.")
    if not host or port is None:
        raise ProxyConfigError(f"Proxy host/port must be configured for scheme {scheme!r}.")

    auth_part = ""
    if credential_ref:
        secret_raw = vault.get_secret(credential_ref)
        if secret_raw:
            user, pwd = _extract_user_pass(secret_raw)
            if user is not None and pwd is not None:
                auth_part = f"{quote(user, safe='')}:{quote(pwd, safe='')}@"
            elif pwd is not None:
                auth_part = f":{quote(pwd, safe='')}@"

    proxy_url = f"{scheme}://{auth_part}{host}:{int(port)}"
    if auth_part:
        redactor.register_secret(proxy_url, hint="proxy_uri")
    return proxy_url


class ProxyRouter:
    """Creates and manages isolated httpx.AsyncClient instances (trust_env=False) per provider."""

    def __init__(
        self,
        db: DatabaseManager,
        vault: SecretVault,
        redactor: SecretRedactor,
        *,
        transport_factory: Any | None = None,
    ) -> None:
        self._db = db
        self._vault = vault
        self._redactor = redactor
        self._transport_factory = transport_factory
        self._clients: dict[tuple[str, int], BuiltProxyClient] = {}

    def _make_httpx_client(
        self,
        *,
        proxy_url: str | None,
        timeout_sec: float,
        verify_ssl: bool = True,
    ) -> httpx.AsyncClient:
        kwargs: dict[str, Any] = {
            "trust_env": False,  # Never inherit OS HTTP_PROXY/HTTPS_PROXY on Windows 11.
            "timeout": httpx.Timeout(timeout_sec, connect=10.0),
            "follow_redirects": False,
            "verify": verify_ssl,
        }
        if self._transport_factory is not None:
            # Injected transport (e.g. MockTransport in tests) must replace mounts rather than using live proxy.
            kwargs["transport"] = self._transport_factory(proxy_url=proxy_url)
        elif proxy_url is not None:
            kwargs["proxy"] = proxy_url
        return httpx.AsyncClient(**kwargs)

    async def _fetch_provider_and_profile(
        self,
        provider_id: str,
    ) -> tuple[dict[str, Any], dict[str, Any] | None]:
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute("SELECT * FROM providers WHERE id = ?;", (provider_id,))
            p_row = await cur.fetchone()
            await cur.close()
            if p_row is None:
                raise ProxyConfigError(f"Unknown provider {provider_id!r}")
            provider_data = dict(p_row)

            profile_data: dict[str, Any] | None = None
            profile_id = provider_data.get("proxy_profile_id")
            if profile_id:
                p_cur = await conn.execute(
                    "SELECT * FROM proxy_profiles WHERE id = ?;",
                    (str(profile_id),),
                )
                prof_row = await p_cur.fetchone()
                await p_cur.close()
                if prof_row is not None:
                    profile_data = dict(prof_row)
            return provider_data, profile_data
        finally:
            await conn.close()

    async def get_profile_client(
        self,
        proxy_profile_id: str,
        *,
        node_index: int = 0,
        timeout_sec: float = 15.0,
    ) -> BuiltProxyClient:
        """Build a client specifically for a proxy_profile (used by GeoDriftChecker)."""
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT * FROM proxy_profiles WHERE id = ?;",
                (proxy_profile_id,),
            )
            row = await cur.fetchone()
            await cur.close()
            if row is None:
                raise ProxyConfigError(f"Unknown proxy profile {proxy_profile_id!r}")
            profile = dict(row)
        finally:
            await conn.close()

        policy = ProxyPolicy(str(profile["proxy_policy"]))
        if policy == ProxyPolicy.DIRECT:
            client = self._make_httpx_client(proxy_url=None, timeout_sec=timeout_sec)
            return BuiltProxyClient(
                provider_id=f"profile:{proxy_profile_id}",
                proxy_profile_id=proxy_profile_id,
                proxy_policy=policy,
                node_index=0,
                scheme="none",
                expected_country=None,
                expected_ip_cidr=None,
                client=client,
            )

        if policy == ProxyPolicy.STATIC_PINNED_PROXY:
            proxy_url = build_proxy_url(
                scheme=profile.get("scheme"),
                host=profile.get("host"),
                port=profile.get("port"),
                credential_ref=profile.get("credential_ref"),
                vault=self._vault,
                redactor=self._redactor,
            )
            if not proxy_url:
                raise ProxyConfigError(f"STATIC_PINNED_PROXY profile {proxy_profile_id!r} missing host/port.")
            client = self._make_httpx_client(proxy_url=proxy_url, timeout_sec=timeout_sec)
            return BuiltProxyClient(
                provider_id=f"profile:{proxy_profile_id}",
                proxy_profile_id=proxy_profile_id,
                proxy_policy=policy,
                node_index=0,
                scheme=str(profile.get("scheme") or "socks5h"),
                expected_country=profile.get("expected_country"),
                expected_ip_cidr=profile.get("expected_ip_cidr"),
                client=client,
            )

        nodes = json.loads(str(profile.get("pool_nodes_json") or "[]"))
        if not nodes:
            raise ProxyConfigError(f"PROXY_POOL profile {proxy_profile_id!r} has no pool_nodes.")
        idx = node_index % len(nodes)
        node = nodes[idx]
        proxy_url = build_proxy_url(
            scheme=node.get("scheme"),
            host=node.get("host"),
            port=node.get("port"),
            credential_ref=node.get("credential_ref"),
            vault=self._vault,
            redactor=self._redactor,
        )
        client = self._make_httpx_client(proxy_url=proxy_url, timeout_sec=timeout_sec)
        return BuiltProxyClient(
            provider_id=f"profile:{proxy_profile_id}",
            proxy_profile_id=proxy_profile_id,
            proxy_policy=policy,
            node_index=idx,
            scheme=str(node.get("scheme") or "socks5h"),
            expected_country=node.get("expected_country"),
            expected_ip_cidr=None,
            client=client,
        )

    async def get_clients_for_provider(
        self,
        provider_id: str,
        *,
        timeout_sec: float = 60.0,
    ) -> list[BuiltProxyClient]:
        """Return ordered isolated clients for a provider (1 for DIRECT/STATIC, N for PROXY_POOL)."""
        provider_data, profile = await self._fetch_provider_and_profile(provider_id)
        policy = ProxyPolicy(str(provider_data["proxy_policy"]))

        if policy == ProxyPolicy.DIRECT:
            cache_key = (provider_id, 0)
            cached = self._clients.get(cache_key)
            if cached is not None and not cached.client.is_closed:
                return [cached]
            built = BuiltProxyClient(
                provider_id=provider_id,
                proxy_profile_id=provider_data.get("proxy_profile_id"),
                proxy_policy=ProxyPolicy.DIRECT,
                node_index=0,
                scheme="none",
                expected_country=None,
                expected_ip_cidr=None,
                client=self._make_httpx_client(proxy_url=None, timeout_sec=timeout_sec),
            )
            self._clients[cache_key] = built
            return [built]

        if profile is None:
            raise ProxyConfigError(
                f"Provider {provider_id!r} requires proxy_policy={policy.value} but has no proxy_profile_id."
            )

        if policy == ProxyPolicy.STATIC_PINNED_PROXY:
            cache_key = (provider_id, 0)
            cached = self._clients.get(cache_key)
            if cached is not None and not cached.client.is_closed:
                return [cached]
            proxy_url = build_proxy_url(
                scheme=profile.get("scheme"),
                host=profile.get("host"),
                port=profile.get("port"),
                credential_ref=profile.get("credential_ref"),
                vault=self._vault,
                redactor=self._redactor,
            )
            if not proxy_url:
                raise ProxyConfigError(
                    f"STATIC_PINNED_PROXY profile {profile['id']!r} for {provider_id!r} is incomplete."
                )
            built = BuiltProxyClient(
                provider_id=provider_id,
                proxy_profile_id=str(profile["id"]),
                proxy_policy=ProxyPolicy.STATIC_PINNED_PROXY,
                node_index=0,
                scheme=str(profile.get("scheme") or "socks5h"),
                expected_country=provider_data.get("geo_pin_country") or profile.get("expected_country"),
                expected_ip_cidr=profile.get("expected_ip_cidr"),
                client=self._make_httpx_client(proxy_url=proxy_url, timeout_sec=timeout_sec),
            )
            self._clients[cache_key] = built
            return [built]

        # PROXY_POOL: return one client per pool node for ordered failover.
        nodes = json.loads(str(profile.get("pool_nodes_json") or "[]"))
        if not nodes:
            raise ProxyConfigError(f"PROXY_POOL profile {profile['id']!r} has no pool_nodes.")

        result: list[BuiltProxyClient] = []
        for idx, node in enumerate(nodes):
            cache_key = (provider_id, idx)
            cached = self._clients.get(cache_key)
            if cached is not None and not cached.client.is_closed:
                result.append(cached)
                continue
            proxy_url = build_proxy_url(
                scheme=node.get("scheme"),
                host=node.get("host"),
                port=node.get("port"),
                credential_ref=node.get("credential_ref"),
                vault=self._vault,
                redactor=self._redactor,
            )
            built = BuiltProxyClient(
                provider_id=provider_id,
                proxy_profile_id=str(profile["id"]),
                proxy_policy=ProxyPolicy.PROXY_POOL,
                node_index=idx,
                scheme=str(node.get("scheme") or "socks5h"),
                expected_country=node.get("expected_country"),
                expected_ip_cidr=None,
                client=self._make_httpx_client(proxy_url=proxy_url, timeout_sec=timeout_sec),
            )
            self._clients[cache_key] = built
            result.append(built)
        return result

    async def resolve_proxy_env_for_provider(self, provider_id: str) -> dict[str, str]:
        """Build isolated HTTP_PROXY/HTTPS_PROXY/ALL_PROXY/NO_PROXY env vars for CLI subprocesses."""
        try:
            provider_data, profile = await self._fetch_provider_and_profile(provider_id)
        except ProxyConfigError:
            return {"NO_PROXY": "127.0.0.1,localhost"}

        policy = ProxyPolicy(str(provider_data["proxy_policy"]))
        if policy == ProxyPolicy.DIRECT or profile is None:
            return {
                "HTTP_PROXY": "",
                "HTTPS_PROXY": "",
                "ALL_PROXY": "",
                "NO_PROXY": "127.0.0.1,localhost",
            }

        proxy_url: str | None = None
        if policy == ProxyPolicy.STATIC_PINNED_PROXY:
            proxy_url = build_proxy_url(
                scheme=profile.get("scheme"),
                host=profile.get("host"),
                port=profile.get("port"),
                credential_ref=profile.get("credential_ref"),
                vault=self._vault,
                redactor=self._redactor,
            )
        else:
            nodes = json.loads(str(profile.get("pool_nodes_json") or "[]"))
            if nodes:
                node = nodes[0]
                proxy_url = build_proxy_url(
                    scheme=node.get("scheme"),
                    host=node.get("host"),
                    port=node.get("port"),
                    credential_ref=node.get("credential_ref"),
                    vault=self._vault,
                    redactor=self._redactor,
                )

        if not proxy_url:
            return {"NO_PROXY": "127.0.0.1,localhost"}
        return {
            "HTTP_PROXY": proxy_url,
            "HTTPS_PROXY": proxy_url,
            "ALL_PROXY": proxy_url,
            "NO_PROXY": "127.0.0.1,localhost",
        }

    async def invalidate_provider(self, provider_id: str) -> None:
        keys = [k for k in self._clients if k[0] == provider_id]
        for key in keys:
            item = self._clients.pop(key)
            if not item.client.is_closed:
                await item.client.aclose()

    async def aclose(self) -> None:
        for item in list(self._clients.values()):
            if not item.client.is_closed:
                await item.client.aclose()
        self._clients.clear()
