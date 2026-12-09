"""Per-provider Proxy Router enforcing DIRECT, STATIC_PINNED_PROXY, and PROXY_POOL isolation."""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

import httpx

from app.core.database import DatabaseManager
from app.core.models import AuditSeverity, ProxyPolicy, utc_now_iso
from app.core.security import SecretRedactor, SecretVault

if TYPE_CHECKING:
    from app.core.database import AuditLogger

logger = logging.getLogger("omniai.network.proxy")

DEFAULT_PROXY_COOLDOWN_SEC = 180.0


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
    endpoint_label: str = "direct"


def classify_proxy_network_error(
    exc: BaseException,
    *,
    using_proxy: bool = False,
) -> tuple[bool, str, str]:
    """Classify httpx, httpcore, and socksio network/proxy/protocol errors.

    Returns:
        (is_recoverable_network_error, error_code, diagnostic_message)
    """
    chain: list[BaseException] = []
    cur: BaseException | None = exc
    while cur is not None and len(chain) < 4:
        chain.append(cur)
        cur = cur.__cause__ or cur.__context__

    is_net_or_proto = False
    is_proto_mismatch = False
    is_proxy_err = False

    for item in chain:
        cls = type(item)
        mod = cls.__module__ or ""
        cls_name = cls.__name__
        item_str = f"{cls_name}: {item}".lower()

        if isinstance(
            item,
            (
                httpx.ProxyError,
                httpx.ConnectError,
                httpx.ConnectTimeout,
                httpx.ReadTimeout,
                httpx.RemoteProtocolError,
                httpx.ProtocolError,
                httpx.NetworkError,
            ),
        ) or mod.startswith(("socksio", "httpcore")) or cls_name in {
            "ProtocolError",
            "ProxyError",
            "RemoteProtocolError",
            "SOCKSError",
        }:
            is_net_or_proto = True

        if isinstance(item, httpx.ProxyError) or cls_name == "ProxyError" or "proxy" in item_str:
            is_proxy_err = True

        if (
            "malformed reply" in item_str
            or mod.startswith("socksio")
            or cls_name in {"ProtocolError", "RemoteProtocolError"}
            or isinstance(item, httpx.RemoteProtocolError)
            or ("socks" in item_str and ("protocol" in item_str or "version" in item_str or "reply" in item_str))
            or "wrong version number" in item_str
        ):
            is_proto_mismatch = True

    if not is_net_or_proto:
        return False, "PROVIDER_ERROR", f"{type(exc).__name__}: {exc}"

    raw_summary = f"{type(exc).__name__}: {exc}"
    if is_proto_mismatch and (using_proxy or "malformed reply" in raw_summary.lower()):
        return (
            True,
            "PROXY_PROTOCOL_MISMATCH",
            f"PROXY_PROTOCOL_MISMATCH: проверьте схему http:// vs socks5:// ({raw_summary})",
        )
    if using_proxy and is_proxy_err:
        return (
            True,
            "PROXY_ERROR",
            f"PROXY_ERROR: сбой подключения через прокси ({raw_summary})",
        )
    return True, "NETWORK_ERROR", raw_summary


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
        audit: AuditLogger | None = None,
        default_cooldown_sec: float = DEFAULT_PROXY_COOLDOWN_SEC,
    ) -> None:
        self._db = db
        self._vault = vault
        self._redactor = redactor
        self._transport_factory = transport_factory
        self._audit = audit
        self._default_cooldown_sec = max(5.0, float(default_cooldown_sec))
        self._clients: dict[tuple[str, int], BuiltProxyClient] = {}
        self._node_cooldown_until: dict[tuple[str, int], float] = {}
        self._node_cooldown_meta: dict[tuple[str, int], dict[str, Any]] = {}

    def set_audit_logger(self, audit: AuditLogger) -> None:
        self._audit = audit

    def _cooldown_key(self, proxy_profile_id: str | None, provider_id: str, node_index: int) -> tuple[str, int]:
        return (str(proxy_profile_id or provider_id), int(node_index))

    def is_node_healthy(
        self,
        proxy_profile_id: str | None,
        provider_id: str,
        node_index: int,
    ) -> bool:
        key = self._cooldown_key(proxy_profile_id, provider_id, node_index)
        until = self._node_cooldown_until.get(key)
        if until is None:
            return True
        if time.monotonic() >= until:
            self._node_cooldown_until.pop(key, None)
            self._node_cooldown_meta.pop(key, None)
            return True
        return False

    def get_unhealthy_nodes_snapshot(self) -> dict[str, dict[str, Any]]:
        now_m = time.monotonic()
        snap: dict[str, dict[str, Any]] = {}
        for key, until in list(self._node_cooldown_until.items()):
            if now_m >= until:
                self._node_cooldown_until.pop(key, None)
                self._node_cooldown_meta.pop(key, None)
                continue
            meta = dict(self._node_cooldown_meta.get(key) or {})
            meta["remaining_cooldown_sec"] = round(max(0.0, until - now_m), 2)
            snap[f"{key[0]}:{key[1]}"] = meta
        return snap

    async def report_proxy_failure(
        self,
        built: BuiltProxyClient,
        *,
        error_code: str,
        reason: str,
        fallback_target: str,
        cooldown_sec: float | None = None,
    ) -> None:
        """Mark a failing proxy node unhealthy with temporary cooldown and emit PROXY_FAILOVER audit."""
        eff_cd = self._default_cooldown_sec if cooldown_sec is None else max(1.0, float(cooldown_sec))
        cd_key = self._cooldown_key(built.proxy_profile_id, built.provider_id, built.node_index)
        safe_reason = self._redactor.redact(reason)
        self._node_cooldown_until[cd_key] = time.monotonic() + eff_cd
        self._node_cooldown_meta[cd_key] = {
            "provider_id": built.provider_id,
            "proxy_profile_id": built.proxy_profile_id,
            "node_index": built.node_index,
            "scheme": built.scheme,
            "endpoint": built.endpoint_label,
            "error_code": error_code,
            "reason": safe_reason,
            "cooldown_sec": eff_cd,
            "marked_at": utc_now_iso(),
        }

        cache_key = (built.provider_id, built.node_index)
        evicted = self._clients.pop(cache_key, None)
        if evicted is not None and not evicted.client.is_closed:
            await evicted.client.aclose()

        if built.proxy_profile_id and built.proxy_policy == ProxyPolicy.STATIC_PINNED_PROXY:
            conn = await self._db.open_connection()
            try:
                await conn.execute(
                    "UPDATE proxy_profiles SET is_healthy = 0, updated_at = ? WHERE id = ?;",
                    (utc_now_iso(), built.proxy_profile_id),
                )
                await conn.commit()
            finally:
                await conn.close()

        if self._audit is not None:
            await self._audit.log_event(
                event_type="PROXY_FAILOVER",
                actor="proxy_router",
                severity=AuditSeverity.WARN,
                target_type="proxy_profile" if built.proxy_profile_id else "provider",
                target_id=built.proxy_profile_id or built.provider_id,
                payload={
                    "provider_id": built.provider_id,
                    "proxy_profile_id": built.proxy_profile_id,
                    "proxy_policy": built.proxy_policy.value,
                    "failed_node_index": built.node_index,
                    "failed_scheme": built.scheme,
                    "failed_endpoint": built.endpoint_label,
                    "error_code": error_code,
                    "reason": safe_reason,
                    "cooldown_sec": int(eff_cd),
                    "fallback_target": fallback_target,
                },
            )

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
            scheme_str = str(profile.get("scheme") or "socks5h")
            built = BuiltProxyClient(
                provider_id=provider_id,
                proxy_profile_id=str(profile["id"]),
                proxy_policy=ProxyPolicy.STATIC_PINNED_PROXY,
                node_index=0,
                scheme=scheme_str,
                expected_country=provider_data.get("geo_pin_country") or profile.get("expected_country"),
                expected_ip_cidr=profile.get("expected_ip_cidr"),
                client=self._make_httpx_client(proxy_url=proxy_url, timeout_sec=timeout_sec),
                endpoint_label=f"{scheme_str}://{profile.get('host')}:{profile.get('port')}",
            )
            self._clients[cache_key] = built
            return [built]

        # PROXY_POOL: return healthy (non-cooldown) pool node clients for ordered failover.
        nodes = json.loads(str(profile.get("pool_nodes_json") or "[]"))
        if not nodes:
            raise ProxyConfigError(f"PROXY_POOL profile {profile['id']!r} has no pool_nodes.")

        profile_id_str = str(profile["id"])
        result: list[BuiltProxyClient] = []
        for idx, node in enumerate(nodes):
            if not self.is_node_healthy(profile_id_str, provider_id, idx):
                continue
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
            scheme_str = str(node.get("scheme") or "socks5h")
            built = BuiltProxyClient(
                provider_id=provider_id,
                proxy_profile_id=profile_id_str,
                proxy_policy=ProxyPolicy.PROXY_POOL,
                node_index=idx,
                scheme=scheme_str,
                expected_country=node.get("expected_country"),
                expected_ip_cidr=None,
                client=self._make_httpx_client(proxy_url=proxy_url, timeout_sec=timeout_sec),
                endpoint_label=f"{scheme_str}://{node.get('host')}:{node.get('port')}",
            )
            self._clients[cache_key] = built
            result.append(built)
        return result

    async def get_direct_fallback_client(
        self,
        provider_id: str,
        *,
        timeout_sec: float = 60.0,
    ) -> BuiltProxyClient:
        """Build an isolated DIRECT fallback client when all non-strict pool proxies are unhealthy."""
        cache_key = (provider_id, -1)
        cached = self._clients.get(cache_key)
        if cached is not None and not cached.client.is_closed:
            return cached
        built = BuiltProxyClient(
            provider_id=provider_id,
            proxy_profile_id=None,
            proxy_policy=ProxyPolicy.DIRECT,
            node_index=-1,
            scheme="none",
            expected_country=None,
            expected_ip_cidr=None,
            client=self._make_httpx_client(proxy_url=None, timeout_sec=timeout_sec),
            endpoint_label="DIRECT",
        )
        self._clients[cache_key] = built
        return built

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
            profile_id_str = str(profile["id"])
            chosen_node: dict[str, Any] | None = None
            for idx, candidate in enumerate(nodes):
                if self.is_node_healthy(profile_id_str, provider_id, idx):
                    chosen_node = candidate
                    break
            if chosen_node is not None:
                proxy_url = build_proxy_url(
                    scheme=chosen_node.get("scheme"),
                    host=chosen_node.get("host"),
                    port=chosen_node.get("port"),
                    credential_ref=chosen_node.get("credential_ref"),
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
