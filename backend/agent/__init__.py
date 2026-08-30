"""AI investigation agent for the exception tail.

The LLM investigates; deterministic code decides. Every claim the model makes is
verified against computed facts before a human sees it, and every step lands in a
tamper-evident audit log.
"""

from .audit import AuditEvent, AuditLog
from .investigator import (
    Investigation,
    Investigator,
    ToolCallRecord,
    build_investigator,
    evidence_plan,
)
from .provider import (
    GeminiProvider,
    HallucinatingProvider,
    LLMProvider,
    LLMResponse,
    MockProvider,
    OfflineProvider,
    OpenAIProvider,
    describe_provider,
    get_provider,
    list_gemini_models,
    load_env,
)
from .tools import TOOL_NAMES, TOOL_SPECS, InvestigationTools, tool_catalogue
from .verification import (
    Claim,
    ClaimStatus,
    VerificationReport,
    collect_facts,
    dataset_identifiers,
    verify_finding,
)

__all__ = [
    "AuditLog", "AuditEvent",
    "Investigator", "Investigation", "ToolCallRecord", "evidence_plan", "build_investigator",
    "LLMProvider", "LLMResponse", "GeminiProvider", "OpenAIProvider", "MockProvider",
    "HallucinatingProvider", "OfflineProvider", "get_provider", "describe_provider",
    "load_env", "list_gemini_models",
    "InvestigationTools", "TOOL_SPECS", "TOOL_NAMES", "tool_catalogue",
    "verify_finding", "VerificationReport", "Claim", "ClaimStatus",
    "collect_facts", "dataset_identifiers",
]
