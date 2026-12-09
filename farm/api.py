"""HTTP API for the assistant.

Run it from the project root:

    uvicorn farm.api:app --reload

    curl -s localhost:8000/chat -H 'content-type: application/json' \\
      -d '{"conversation_id": "demo", "customer_id": 1, "message": "Do you have tomatoes?"}'

Send the same `conversation_id` again to continue a conversation. When a
reply has `awaiting_confirmation: true`, the next message in that
conversation is taken as the customer's yes or no to the order shown.

Conversation memory is kept in this process, so it is lost on restart and is
not shared between processes. Version 1 has no user accounts (docs/SPEC.md):
the caller says which customer is chatting.
"""

import os
import threading
from typing import Annotated, Any

from fastapi import FastAPI
from pydantic import BaseModel, Field, StringConstraints

from farm.graph import build_graph, chat

MODEL_VAR = "FARM_MODEL"
DEFAULT_MODEL = "claude-haiku-5-5"

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class ChatRequest(BaseModel):
    conversation_id: Annotated[Text, Field(max_length=100)]
    customer_id: int = Field(gt=0, lt=2**31)
    message: Annotated[Text, Field(max_length=2000)]


class ChatResponse(BaseModel):
    conversation_id: str
    reply: str
    awaiting_confirmation: bool
    behavior: str
    agents: list[str]


def _default_graph() -> Any:
    from langchain_anthropic import ChatAnthropic

    return build_graph(ChatAnthropic(model=os.environ.get(MODEL_VAR, DEFAULT_MODEL)))


def create_app(graph: Any = None) -> FastAPI:
    """Build the API. Pass a graph to use it instead of the default one."""
    app = FastAPI(title="Meadowbrook Farm Assistant")
    holder = {"graph": graph}
    lock = threading.Lock()

    def get_graph() -> Any:
        # Built on first use, so importing this module needs no API key.
        with lock:
            if holder["graph"] is None:
                holder["graph"] = _default_graph()
            return holder["graph"]

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.post("/chat")
    def post_chat(request: ChatRequest) -> ChatResponse:
        turn = chat(get_graph(), request.conversation_id, request.customer_id, request.message)
        return ChatResponse(conversation_id=request.conversation_id, **turn)

    return app


app = create_app()
