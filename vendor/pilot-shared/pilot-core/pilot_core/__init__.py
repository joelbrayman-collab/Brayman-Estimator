"""pilot-core: the shared PILOT engine (PILOT-003). Python 3.9 compatible, standard library only."""

from __future__ import annotations

__version__ = "0.1.0"
CONTRACT_VERSION = "1.1"

from pilot_core.contracts import (  # noqa: E402,F401
    Actor, AttachmentRef, ConfirmationRequest, ConversationStore, ExecutionReceipt, Message, ModelProvider,
    PilotError, ProviderRequest, ProviderResponse, RecordRef, StreamEvent, ToolCall, ToolSpec, Usage,
    VerificationResult,
)
from pilot_core.engine import PilotEngine, TurnResult  # noqa: E402,F401
from pilot_core.store import InMemoryConversationStore  # noqa: E402,F401
from pilot_core.sqlite_store import SqliteConversationStore  # noqa: E402,F401
from pilot_core.tools import PilotTool, ToolContext, ToolRegistry  # noqa: E402,F401
