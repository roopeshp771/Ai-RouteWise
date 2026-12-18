import json
import sqlite3
from typing import Literal

from fastapi import FastAPI, HTTPException, Query
from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AuthenticationError,
    RateLimitError,
)
from pydantic import BaseModel, ConfigDict, Field

from ai import AIConfigurationError, ask_ai_with_tool
from backend import compare_routes, retrieve_relevant_chunks
from db import (
    get_chat_history,
    get_recent_comparisons,
    save_chat_message,
    save_comparison,
    seed_routes,
)


app = FastAPI(title="ROUTEWISE API", version="1.0.0")


class APIRequestModel(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)


class RouteCompareRequest(APIRequestModel):
    origin: str = Field(min_length=1, max_length=100)
    destination: str = Field(min_length=1, max_length=100)
    priority: Literal["fastest", "cheapest", "fewest_transfers"]


class RouteResponse(BaseModel):
    id: int
    route_name: str
    transport_mode: str
    travel_time_min: int
    cost_inr: int
    transfers: int


class RouteCompareResponse(BaseModel):
    origin: str
    destination: str
    priority: str
    recommended_route_id: int
    recommendation_reason: str
    routes: list[RouteResponse]


class ChatRequest(APIRequestModel):
    session_id: str = Field(min_length=1, max_length=100)
    message: str = Field(min_length=1, max_length=1000)


class ChatResponse(BaseModel):
    session_id: str
    reply: str
    sources: list[str]
    tool_used: str | None


class ChatHistoryResponse(BaseModel):
    recent_comparisons: list[dict[str, object]]
    recent_chats: list[dict[str, object]]


class HealthResponse(BaseModel):
    status: str
    service: str
    routes_loaded: int


def _initialize_database() -> int:
    """Create the schema and sample routes before serving API data."""
    return seed_routes()


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    """Report API health after confirming that SQLite is available."""
    try:
        routes_loaded = _initialize_database()
    except sqlite3.Error as error:
        raise HTTPException(
            status_code=503,
            detail="The route database is currently unavailable.",
        ) from error

    return HealthResponse(
        status="ok",
        service="routewise-api",
        routes_loaded=routes_loaded,
    )


@app.post("/routes/compare", response_model=RouteCompareResponse)
def routes_compare(request: RouteCompareRequest) -> RouteCompareResponse:
    """Compare and save routes using the shared route backend and DB helpers."""
    try:
        _initialize_database()
        comparison = compare_routes(
            request.origin,
            request.destination,
            request.priority,
        )
        save_comparison(
            comparison["origin"],
            comparison["destination"],
            comparison["priority"],
            comparison["recommended_route_id"],
            comparison["recommendation_reason"],
        )
    except ValueError as error:
        if str(error).startswith("No sample routes are available"):
            raise HTTPException(status_code=404, detail=str(error)) from error
        raise HTTPException(status_code=422, detail=str(error)) from error
    except sqlite3.Error as error:
        raise HTTPException(
            status_code=503,
            detail="The route database is currently unavailable.",
        ) from error

    return RouteCompareResponse(
        origin=comparison["origin"],
        destination=comparison["destination"],
        priority=comparison["priority"],
        recommended_route_id=comparison["recommended_route_id"],
        recommendation_reason=comparison["recommendation_reason"],
        routes=[
            RouteResponse(
                id=route["id"],
                route_name=route["route_name"],
                transport_mode=route["transport_mode"],
                travel_time_min=route["travel_time_min"],
                cost_inr=route["cost_inr"],
                transfers=route["transfers"],
            )
            for route in comparison["routes"]
        ],
    )


@app.post("/chat", response_model=ChatResponse)
def chat(request: ChatRequest) -> ChatResponse:
    """Answer a grounded question and persist both conversation turns."""
    try:
        _initialize_database()
        previous_messages = get_chat_history(request.session_id)
        chunks = retrieve_relevant_chunks(request.message, top_k=3)
        context = "\n\n".join(
            f"[Source: {chunk['doc_name']}]\n{chunk['text']}"
            for chunk in chunks
        )
        history = [
            {"role": message["role"], "content": message["message"]}
            for message in previous_messages
        ]
        ai_reply = ask_ai_with_tool(
            request.message,
            context=context,
            history=history,
        )
        source_names = sorted({chunk["doc_name"] for chunk in chunks})
        save_chat_message(request.session_id, "user", request.message)
        save_chat_message(
            request.session_id,
            "assistant",
            ai_reply["text"],
            source_docs=json.dumps(source_names),
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except (AIConfigurationError, AuthenticationError) as error:
        raise HTTPException(
            status_code=503,
            detail=(
                "AI Assistant is currently unavailable (API key missing or invalid). "
                "You can still compare routes normally!"
            ),
        ) from error
    except RateLimitError as error:
        raise HTTPException(
            status_code=503,
            detail="Gemini is busy. Please wait a moment and try again.",
        ) from error
    except APITimeoutError as error:
        raise HTTPException(
            status_code=503,
            detail="The request to Gemini timed out. Please try again.",
        ) from error
    except APIConnectionError as error:
        raise HTTPException(
            status_code=503,
            detail="Could not connect to Gemini. Please try again later.",
        ) from error
    except APIStatusError as error:
        if error.status_code in {401, 403}:
            detail = (
                "AI Assistant is currently unavailable (API key missing or invalid). "
                "You can still compare routes normally!"
            )
        else:
            detail = "Gemini is temporarily unavailable. Please try again later."
        raise HTTPException(
            status_code=503,
            detail=detail,
        ) from error
    except (RuntimeError, OSError, sqlite3.Error) as error:
        raise HTTPException(
            status_code=503,
            detail="The AI assistant or its supporting service is currently unavailable.",
        ) from error

    return ChatResponse(
        session_id=request.session_id,
        reply=ai_reply["text"],
        sources=source_names,
        tool_used=(
            "analyze_traffic_and_navigate"
            if ai_reply["tool_used"]
            else None
        ),
    )


@app.get("/history", response_model=ChatHistoryResponse)
def history(
    limit: int = Query(default=10, ge=1, le=50),
    session_id: str = Query(default="api-demo-1", min_length=1, max_length=100),
) -> ChatHistoryResponse:
    """Return recent comparisons and chats for the requested API session."""
    try:
        _initialize_database()
        recent_comparisons = get_recent_comparisons(limit)
        recent_chats = get_chat_history(session_id, limit)
    except sqlite3.Error as error:
        raise HTTPException(
            status_code=503,
            detail="The route database is currently unavailable.",
        ) from error

    return ChatHistoryResponse(
        recent_comparisons=recent_comparisons,
        recent_chats=recent_chats,
    )
