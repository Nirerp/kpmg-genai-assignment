"""Stateless HTTP boundary for the medical-services chatbot."""

from contextlib import closing
from functools import lru_cache
import os
from pathlib import Path
import sqlite3
import time
from typing import Literal
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from dotenv import load_dotenv
from opentelemetry.trace.status import Status, StatusCode
from openai import APIError
from pydantic import BaseModel, Field

from .index import open_index
from .collection import CollectionError, collect_turn
from .kb import HMOS, TIERS
from .profile import profile_issues
from .qa import ChatService, GroundingError
from .telemetry import logger, request_id_var, trace_id, tracer


ROOT = Path(__file__).resolve().parents[3]
app = FastAPI(title="Medical Services Chat", version="1.0.0")


class Message(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=4000)


class TurnRequest(BaseModel):
    phase: Literal["collect", "qa"]
    message: str = Field(min_length=1, max_length=2000)
    profile: dict[str, str | int | None] = Field(default_factory=dict)
    confirmed: bool = False
    awaiting_confirmation: bool = False
    history: list[Message] = Field(default_factory=list, max_length=40)


class Citation(BaseModel):
    source_id: str
    source_file: str
    source_row: int | None
    service: str
    hmo: str
    tier: str | None
    excerpt: str


class TurnResponse(BaseModel):
    phase: Literal["collect", "qa"]
    reply: str
    profile: dict[str, str | int | None]
    confirmed: bool
    awaiting_confirmation: bool = False
    citations: list[Citation]
    request_id: str


@lru_cache(maxsize=1)
def get_chat_service() -> ChatService:
    return ChatService.from_environment(ROOT)


@app.middleware("http")
async def correlate(request: Request, call_next):
    request_id = uuid4().hex
    token = request_id_var.set(request_id)
    started = time.perf_counter()
    with tracer.start_as_current_span("chat.http", record_exception=False) as span:
        try:
            response = await call_next(request)
        except Exception as error:
            span.set_attribute("error_type", type(error).__name__)
            logger.error("request_failed", extra={
                "event": "request_failed", "request_id": request_id,
                "trace_id": trace_id(), "error_type": type(error).__name__,
            })
            response = JSONResponse(status_code=500, content={
                "detail": "Internal chat error", "request_id": request_id,
            })
        span.set_attribute("status_code", response.status_code)
        if response.status_code >= 500:
            span.set_status(Status(StatusCode.ERROR))
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Trace-ID"] = trace_id()
        logger.info("request_complete", extra={
            "event": "request_complete", "request_id": request_id,
            "trace_id": trace_id(), "status_code": response.status_code,
            "duration_ms": round((time.perf_counter() - started) * 1000, 2),
        })
    request_id_var.reset(token)
    return response


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, error: RequestValidationError):
    logger.warning("invalid_request", extra={
        "event": "invalid_request", "request_id": request_id_var.get(),
        "trace_id": trace_id(), "status_code": 422,
    })
    return JSONResponse(status_code=422, content={"detail": "Invalid chat request"})


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/ready")
def ready() -> dict[str, str]:
    load_dotenv(ROOT / ".env")
    try:
        with closing(open_index(
            ROOT / "data/phase_2",
            Path(os.getenv("CHAT_INDEX_PATH", ROOT / ".run/chat-index.sqlite")),
            os.getenv("AZURE_OPENAI_EMBEDDING_DEPLOYMENT", "text-embedding-ada-002"),
        )):
            pass
    except (ValueError, OSError, sqlite3.DatabaseError) as error:
        logger.error("index_unavailable", extra={
            "event": "index_unavailable", "request_id": request_id_var.get(),
            "trace_id": trace_id(), "error_type": type(error).__name__,
        })
        raise HTTPException(status_code=503, detail="Knowledge index unavailable") from error
    return {"status": "ready"}


async def _answer_with_errors(service: ChatService, question: str, hmo: str,
                              tier: str | None, history: list[dict], phase: str):
    try:
        return (await service.answer_contact(question, hmo) if tier is None else
                await service.answer(question, hmo, tier, history))
    except GroundingError as error:
        logger.error("grounding_failed", extra={
            "event": "grounding_failed", "phase": phase,
            "request_id": request_id_var.get(), "trace_id": trace_id(),
            "error_type": type(error).__name__, "reason": str(error),
        })
        raise HTTPException(status_code=502, detail="Could not verify answer sources") from error
    except (APIError, TimeoutError) as error:
        logger.error("azure_chat_failed", extra={
            "event": "azure_chat_failed", "phase": phase,
            "request_id": request_id_var.get(), "trace_id": trace_id(),
            "error_type": type(error).__name__,
        })
        raise HTTPException(status_code=502, detail="Answer generation unavailable") from error
    except (ValueError, OSError, sqlite3.DatabaseError) as error:
        raise HTTPException(status_code=503, detail="Knowledge index unavailable") from error


@app.post("/v1/medical-chat/turn", response_model=TurnResponse)
async def turn(request: TurnRequest, service: ChatService = Depends(get_chat_service)):
    if request.phase == "collect":
        try:
            result = await collect_turn(
                service._client(), request.message, request.profile,
                [message.model_dump() for message in request.history],
                request.awaiting_confirmation,
                deployment=os.getenv("AZURE_OPENAI_COLLECTION_DEPLOYMENT", "gpt-4o-mini"),
            )
        except CollectionError as error:
            logger.error("collection_failed", extra={
                "event": "collection_failed", "phase": "collect",
                "request_id": request_id_var.get(), "trace_id": trace_id(),
                "error_type": type(error).__name__,
            })
            raise HTTPException(status_code=502, detail="Could not collect profile") from error
        except (APIError, TimeoutError) as error:
            logger.error("collection_failed", extra={
                "event": "collection_failed", "phase": "collect",
                "request_id": request_id_var.get(), "trace_id": trace_id(),
                "error_type": type(error).__name__,
            })
            raise HTTPException(status_code=502, detail="Collection service unavailable") from error
        except ValueError as error:
            raise HTTPException(status_code=503, detail="Azure settings unavailable") from error
        if result.public_contact_question and result.contact_hmo in HMOS:
            reply, citations = await _answer_with_errors(
                service, result.public_contact_question, result.contact_hmo,
                None, [], "collect")
            return TurnResponse(
                phase=result.phase, reply=f"{reply}\n\n{result.reply}",
                profile=result.profile,
                confirmed=result.confirmed,
                awaiting_confirmation=result.awaiting_confirmation,
                citations=citations, request_id=request_id_var.get(),
            )
        return TurnResponse(
            phase=result.phase, reply=result.reply, profile=result.profile,
            confirmed=result.confirmed,
            awaiting_confirmation=result.awaiting_confirmation,
            citations=[], request_id=request_id_var.get(),
        )
    hmo = request.profile.get("hmoName")
    tier = request.profile.get("insuranceTier")
    if not request.confirmed or profile_issues(request.profile):
        raise HTTPException(status_code=409, detail="Confirm a valid profile before Q&A")
    reply, citations = await _answer_with_errors(
        service, request.message, str(hmo), str(tier),
        [message.model_dump() for message in request.history], "qa")
    return TurnResponse(phase="qa", reply=reply, profile=request.profile,
                        confirmed=True, citations=citations,
                        request_id=request_id_var.get())


@app.get("/v1/medical-chat/sources/{source_id}", response_model=Citation)
def get_source(source_id: str, service: ChatService = Depends(get_chat_service)):
    try:
        source = service.source(source_id)
    except (ValueError, OSError, sqlite3.DatabaseError) as error:
        raise HTTPException(status_code=503, detail="Knowledge index unavailable") from error
    if source is None:
        raise HTTPException(status_code=404, detail="Source not found")
    return source
