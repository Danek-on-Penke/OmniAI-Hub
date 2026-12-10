"""DLP Secret Scrubber for shielding API keys, JWTs, private keys, and .env blocks before cloud egress."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.core.models import Contour, CostTier, ProviderModel, ProviderStatus

REDACTED_SECRET_TOKEN = "[REDACTED_SECRET]"

_PRIVATE_KEY_RE = re.compile(
    r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----[\s\S]*?-----END (?:[A-Z0-9 ]+ )?PRIVATE KEY-----",
    re.MULTILINE,
)
_OPENAI_KEY_RE = re.compile(r"\bsk-(?:proj-|svcacct-|live-|test-|omni-)?[A-Za-z0-9_-]{20,}\b")
_ANTHROPIC_KEY_RE = re.compile(r"\bsk-ant-[A-Za-z0-9_-]{16,}\b")
_GROQ_KEY_RE = re.compile(r"\bgsk_[A-Za-z0-9]{16,}\b")
_GOOGLE_KEY_RE = re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b")
_GITHUB_KEY_RE = re.compile(
    r"\b(?:(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{22,})\b"
)
_AWS_KEY_RE = re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")
_HF_KEY_RE = re.compile(r"\bhf_[A-Za-z0-9]{20,}\b")
_SLACK_KEY_RE = re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{16,}\b")
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")

_ENV_ASSIGNMENT_RE = re.compile(
    r"(?im)((?:^|[ \t\"'`\\])(?:export[ \t]+)?[A-Z0-9_]*(?:PASSWORD|PASSWD|SECRET|API_KEY|ACCESS_KEY|AUTH_TOKEN|PRIVATE_KEY|TOKEN|CLIENT_SECRET)[ \t]*=[ \t]*)(\"[^\r\n\"]+\"|'[^\r\n']+'|[^\s#\"'\r\n,;}\]]+)"
)

_TOKEN_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private_key", _PRIVATE_KEY_RE),
    ("anthropic_api_key", _ANTHROPIC_KEY_RE),
    ("openai_api_key", _OPENAI_KEY_RE),
    ("groq_api_key", _GROQ_KEY_RE),
    ("google_api_key", _GOOGLE_KEY_RE),
    ("github_token", _GITHUB_KEY_RE),
    ("aws_access_key", _AWS_KEY_RE),
    ("huggingface_token", _HF_KEY_RE),
    ("slack_token", _SLACK_KEY_RE),
    ("jwt_token", _JWT_RE),
)


@dataclass(slots=True)
class DlpScrubResult:
    text: str
    redacted_count: int = 0
    matched_categories: list[str] = field(default_factory=list)


def scrub_secrets_for_egress(text: str) -> DlpScrubResult:
    """Scan and mask secret tokens, private keys, and .env credential assignments with [REDACTED_SECRET]."""
    if not text:
        return DlpScrubResult(text=text, redacted_count=0, matched_categories=[])

    current = text
    total_count = 0
    categories: list[str] = []

    for category, pattern in _TOKEN_PATTERNS:
        current, count = pattern.subn(REDACTED_SECRET_TOKEN, current)
        if count > 0:
            total_count += count
            if category not in categories:
                categories.append(category)

    env_hits = 0

    def _replace_env(match: re.Match[str]) -> str:
        nonlocal env_hits
        prefix = match.group(1)
        val = match.group(2)
        stripped = val.strip().strip("\"'")
        if not stripped or stripped == REDACTED_SECRET_TOKEN or stripped.startswith("[REDACTED"):
            return match.group(0)
        env_hits += 1
        if val.startswith('"') and val.endswith('"'):
            return f'{prefix}"{REDACTED_SECRET_TOKEN}"'
        if val.startswith("'") and val.endswith("'"):
            return f"{prefix}'{REDACTED_SECRET_TOKEN}'"
        return f"{prefix}{REDACTED_SECRET_TOKEN}"

    current = _ENV_ASSIGNMENT_RE.sub(_replace_env, current)
    if env_hits > 0:
        total_count += env_hits
        if "env_secret" not in categories:
            categories.append("env_secret")

    return DlpScrubResult(
        text=current,
        redacted_count=total_count,
        matched_categories=categories,
    )


def should_apply_dlp(
    provider: ProviderStatus,
    model: ProviderModel,
    *,
    dlp_enabled: bool,
    dlp_allow_paid_zero_retention: bool,
) -> tuple[bool, str]:
    """Return (should_scrub, policy_reason) for routing to the target provider/model."""
    # Stage 6B invariant: Web-Chat Bridge (Contour D) is an external web surface and MUST ALWAYS run DLP
    if provider.contour == Contour.WEB_HANDOFF:
        return True, "web_chat_bridge_mandatory"

    if not dlp_enabled:
        return False, "dlp_disabled"

    # Local Contour B never leaves user hardware -> keep unmasked
    origin = (model.origin_country or provider.origin_country or "").strip().upper()
    if provider.contour == Contour.LOCAL_RUNTIME or origin == "LOCAL":
        return False, "local_contour_b"

    # External free models / :free tiers are ALWAYS scrubbed when DLP is enabled
    role_tags_lower = {tag.strip().lower() for tag in model.role_tags}
    is_free_external = (
        model.cost_tier == CostTier.LOCAL_FREE
        or ":free" in model.model_slug.lower()
        or "free" in role_tags_lower
    )
    if is_free_external:
        return True, "external_free_tier"

    # Paid API / CLI bridges can optionally skip DLP if user enabled Zero-Retention trust
    if dlp_allow_paid_zero_retention:
        return False, "paid_zero_retention_allowed"

    return True, "external_paid_api"
