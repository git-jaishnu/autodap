"""Optional AI-assisted hardware description interface.

Design principles:
  - AI NEVER generates raw Tcl executed by OpenOCD.
  - AI may only propose structured fields matching `HardwareDescription`, which
    are subsequently validated and rendered deterministically.
  - Never simulates or fabricates AI responses. If no API credentials are
    configured, this backend explicitly reports itself as UNAVAILABLE.
"""

from __future__ import annotations

import os
from abc import ABC, abstractmethod
from dataclasses import dataclass

from .discovery import HardwareFingerprint


@dataclass(frozen=True)
class AIBackendStatus:
    name: str
    available: bool
    tested: bool
    reason: str


@dataclass(frozen=True)
class AIHardwareProposal:
    """Structured proposal returned by a real LLM backend (never raw Tcl)."""

    vendor: str
    family: str
    candidates: list[str]
    confidence: str
    rationale: str
    model_name: str


class HardwareDescriptionAIBackend(ABC):
    """Extensible interface for LLM-assisted datasheet/register interpretation."""

    @abstractmethod
    def status(self) -> AIBackendStatus:
        """Return availability metadata without making network calls."""

    @abstractmethod
    def propose_description(
        self,
        fingerprint: HardwareFingerprint,
        doc_snippets: list[str] | None = None,
    ) -> AIHardwareProposal:
        """Interpret observed hardware registers + doc excerpts into structured data."""


class UnavailableAIBackend(HardwareDescriptionAIBackend):
    """Default backend when no authorized LLM API credentials are configured."""

    def __init__(self, reason: str) -> None:
        self._reason = reason

    def status(self) -> AIBackendStatus:
        return AIBackendStatus(
            name="none",
            available=False,
            tested=False,
            reason=self._reason,
        )

    def propose_description(
        self,
        fingerprint: HardwareFingerprint,
        doc_snippets: list[str] | None = None,
    ) -> AIHardwareProposal:
        raise RuntimeError(f"AI-assisted backend unavailable: {self._reason}")


def get_ai_backend() -> HardwareDescriptionAIBackend:
    """Inspect environment for authorized AI credentials without exposing secrets.

    NOTE: Today's POC does not bundle an HTTP LLM client dependency; even when
    an API key is present, it is not invoked automatically without explicit user
    authorization and an installed provider SDK.
    """
    has_key = bool(os.environ.get("AUTODAP_AI_API_KEY") or os.environ.get("OPENAI_API_KEY"))
    if not has_key:
        return UnavailableAIBackend(
            "No AI API credentials configured (set AUTODAP_AI_API_KEY to enable a future provider)."
        )
    return UnavailableAIBackend(
        "API key detected in environment, but AI-assisted mode is intentionally disabled in this "
        "POC pending explicit authorization and provider adapter installation."
    )
