"""Browser Smart-Handoff (Contour D) pairing, scoped HMAC auth, sessions, and clipping."""

from app.handoff.service import (
    HandoffAuthError,
    HandoffConflictError,
    HandoffNotFoundError,
    HandoffPairingError,
    HandoffService,
    HandoffTokenRecord,
)

__all__ = [
    "HandoffAuthError",
    "HandoffConflictError",
    "HandoffNotFoundError",
    "HandoffPairingError",
    "HandoffService",
    "HandoffTokenRecord",
]
