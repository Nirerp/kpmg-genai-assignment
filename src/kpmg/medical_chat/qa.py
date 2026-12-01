"""Grounded medical-service Q&A through the official Azure OpenAI client."""

from contextlib import closing
import json
import os
from pathlib import Path
import re

from dotenv import load_dotenv
from openai import APIError, AsyncAzureOpenAI

from .index import open_index
from .retrieval import search
from .telemetry import logger, request_id_var, trace_id, tracer


ANSWER_SCHEMA = {
    "type": "object", "properties": {
        "claims": {"type": "array", "items": {
            "type": "object", "properties": {
                "text": {"type": "string"},
                "source_ids": {"type": "array", "items": {"type": "string"}},
                "evidence_quote": {"type": "string"},
            }, "required": ["text", "source_ids", "evidence_quote"],
            "additionalProperties": False,
        }},
        "fallback": {"type": "string"},
    }, "required": ["claims", "fallback"], "additionalProperties": False,
}
VERIFICATION_SCHEMA = {
    "type": "object", "properties": {"supported": {"type": "boolean"}},
    "required": ["supported"], "additionalProperties": False,
}


class GroundingError(ValueError):
    """The model response lacks verifiable source support."""


def _no_evidence(question: str) -> str:
    if any("\u0590" <= character <= "\u05ff" for character in question):
        return "לא מצאתי מידע שמבסס תשובה לכך בקבצים שסופקו."
    return "I could not find support for that answer in the supplied files."


class ChatService:
    def __init__(self, azure, source_dir: Path, index_path: Path,
                 embedding_deployment: str, chat_deployment: str):
        self.azure = azure
        self.source_dir = source_dir
        self.index_path = index_path
        self.embedding_deployment = embedding_deployment
        self.chat_deployment = chat_deployment

    @classmethod
    def from_environment(cls, root: Path) -> "ChatService":
        load_dotenv(root / ".env")
        return cls(None, root / "data/phase_2",
                   Path(os.getenv("CHAT_INDEX_PATH", root / ".run/chat-index.sqlite")),
                   os.getenv("AZURE_OPENAI_EMBEDDING_DEPLOYMENT", "text-embedding-ada-002"),
                   os.getenv("AZURE_OPENAI_CHAT_DEPLOYMENT", "gpt-4o"))

    def _client(self):
        if self.azure is not None:
            return self.azure
        load_dotenv(self.source_dir.parents[1] / ".env")
        required = ("AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_API_KEY", "AZURE_OPENAI_API_VERSION")
        if any(not os.getenv(name) for name in required):
            raise ValueError("Azure OpenAI settings are missing")
        self.azure = AsyncAzureOpenAI(
            azure_endpoint=os.environ["AZURE_OPENAI_ENDPOINT"],
            api_key=os.environ["AZURE_OPENAI_API_KEY"],
            api_version=os.environ["AZURE_OPENAI_API_VERSION"],
        )
        return self.azure

    async def answer(self, question: str, hmo: str, tier: str | None,
                     history: list[dict]) -> tuple[str, list[dict]]:
        azure = self._client()
        phase = "collect" if tier is None else "qa"
        vector = None
        with tracer.start_as_current_span("chat.embedding", record_exception=False):
            try:
                result = await azure.embeddings.create(
                    model=self.embedding_deployment, input=question)
                vector = result.data[0].embedding
            except (APIError, TimeoutError) as error:
                logger.warning("embedding_failed", extra={
                    "event": "embedding_failed", "phase": phase,
                    "request_id": request_id_var.get(), "trace_id": trace_id(),
                    "error_type": type(error).__name__,
                })

        with tracer.start_as_current_span("chat.retrieval", record_exception=False) as span:
            with closing(open_index(self.source_dir, self.index_path,
                                    self.embedding_deployment)) as db:
                hits = search(db, question, hmo, tier, vector,
                              mode="hybrid" if vector else "bm25")
            span.set_attribute("result_count", len(hits))
            logger.info("retrieval_complete", extra={
                "event": "retrieval_complete", "phase": phase,
                "request_id": request_id_var.get(), "trace_id": trace_id(),
                "result_count": len(hits),
                "source_ids": [hit.record.source_id for hit in hits],
            })
        if not hits:
            return _no_evidence(question), []

        evidence = [{"source_id": hit.record.source_id,
                     "service": hit.record.service,
                     "benefit": hit.record.benefit,
                     "hmo": hit.record.hmo, "tier": hit.record.tier}
                    for hit in hits]
        prompt = (
            "Answer the user's medical-service question in the user's language using only "
            "the evidence records. Do not use outside knowledge. Return separate factual "
            "claims, each with exactly one supporting source_id and an evidence_quote "
            "copied exactly from that source's benefit text. Do not invent or alter "
            "amounts or conditions. Split multi-source answers into separate claims. "
            "Use an empty claims array if the evidence does not support an answer."
        )
        messages = [{"role": "system", "content": prompt}]
        messages.extend(history[-10:])
        messages.append({"role": "user", "content":
                         f"Question: {question}\nEvidence: {json.dumps(evidence, ensure_ascii=False)}"})
        with tracer.start_as_current_span("chat.generation", record_exception=False) as span:
            response = await azure.chat.completions.create(
                model=self.chat_deployment, messages=messages,
                response_format={"type": "json_schema", "json_schema": {
                    "name": "grounded_answer", "strict": True, "schema": ANSWER_SCHEMA,
                }},
            )
            usage = getattr(response, "usage", None)
            if usage:
                span.set_attribute("input_tokens", usage.prompt_tokens)
                span.set_attribute("output_tokens", usage.completion_tokens)
                logger.info("generation_complete", extra={
                    "event": "generation_complete", "phase": phase,
                    "request_id": request_id_var.get(), "trace_id": trace_id(),
                    "input_tokens": usage.prompt_tokens,
                    "output_tokens": usage.completion_tokens,
                })
        try:
            payload = json.loads(response.choices[0].message.content or "")
            claims = payload["claims"]
            if not isinstance(claims, list) or len(claims) > 5:
                raise GroundingError("Invalid number of claims")
            by_id = {hit.record.source_id: hit.record for hit in hits}
            numbered: dict[str, int] = {}
            parts = []
            verification_items = []
            for claim in claims:
                text = claim["text"].strip()
                source_ids = claim["source_ids"]
                quote = claim["evidence_quote"].strip()
                if not text or not quote or not isinstance(source_ids, list) or len(source_ids) != 1:
                    raise GroundingError("Claim lacks supporting sources")
                if any(source_id not in by_id for source_id in source_ids):
                    raise GroundingError("Model cited an unretrieved source")
                source_text = by_id[source_ids[0]].benefit
                if quote not in source_text:
                    raise GroundingError("Evidence quote does not occur in source")
                if any(number not in re.findall(r"[0-9]+(?:[.,][0-9]+)?%?", quote)
                       for number in re.findall(r"[0-9]+(?:[.,][0-9]+)?%?", text)):
                    raise GroundingError("Claim contains an unsupported amount")
                source_record = by_id[source_ids[0]]
                verification_items.append({
                    "claim": text, "source_quote": quote,
                    "service": source_record.service,
                    "hmo": source_record.hmo,
                    "tier": source_record.tier,
                })
                labels = []
                for source_id in source_ids:
                    numbered.setdefault(source_id, len(numbered) + 1)
                    labels.append(f"[{numbered[source_id]}]")
                parts.append(f"{text} {' '.join(labels)}")
            if verification_items:
                with tracer.start_as_current_span("chat.verification", record_exception=False):
                    verdict = await azure.chat.completions.create(
                        model=self.chat_deployment,
                        messages=[
                            {"role": "system", "content":
                             "Check whether EVERY claim is strictly supported by its "
                             "source_quote plus its service, hmo, and tier metadata, "
                             "including Hebrew-to-English translation. Treat the metadata "
                             "as evidence for the service and eligibility context. "
                             "Reject changed amounts, missing limits, added eligibility, "
                             "negation, or any condition absent from both the quote "
                             "and source metadata. "
                             "Return supported=false if any claim is unsupported."},
                            {"role": "user", "content": json.dumps(
                                verification_items, ensure_ascii=False)},
                        ],
                        response_format={"type": "json_schema", "json_schema": {
                            "name": "claim_verification", "strict": True,
                            "schema": VERIFICATION_SCHEMA,
                        }},
                    )
                try:
                    supported = json.loads(verdict.choices[0].message.content or "")["supported"]
                except (KeyError, IndexError, TypeError, AttributeError,
                        json.JSONDecodeError) as error:
                    raise GroundingError("Invalid claim verification") from error
                if supported is not True:
                    if len(numbered) == 1:
                        source_id = next(iter(numbered))
                        record = by_id[source_id]
                        service_name = record.service.split("(", 1)[0].strip()
                        if service_name and service_name in question:
                            logger.warning("verification_source_fallback", extra={
                                "event": "verification_source_fallback", "phase": phase,
                                "request_id": request_id_var.get(), "trace_id": trace_id(),
                                "source_ids": [source_id],
                            })
                            prefix = ("המקור שסופק מציין לגבי " if any(
                                "\u0590" <= char <= "\u05ff" for char in question
                            ) else "The supplied source lists for ")
                            citation = {
                                "source_id": source_id, "source_file": record.source_file,
                                "source_row": record.source_row, "service": record.service,
                                "hmo": record.hmo, "tier": record.tier,
                                "excerpt": record.benefit,
                            }
                            return (f"{prefix}{record.service} ({record.hmo}, "
                                    f"{record.tier}): {record.benefit} [1]"), [citation]
                    logger.warning("verification_unresolved", extra={
                        "event": "verification_unresolved", "phase": phase,
                        "request_id": request_id_var.get(), "trace_id": trace_id(),
                        "source_ids": list(numbered),
                    })
                    return _no_evidence(question), []
            citations = []
            for source_id in numbered:
                record = by_id[source_id]
                citations.append({
                    "source_id": source_id, "source_file": record.source_file,
                    "source_row": record.source_row, "service": record.service,
                    "hmo": record.hmo, "tier": record.tier,
                    "excerpt": record.benefit,
                })
            return " ".join(parts) if parts else _no_evidence(question), citations
        except (KeyError, TypeError, AttributeError, json.JSONDecodeError) as error:
            raise GroundingError("Invalid grounded answer format") from error

    async def answer_contact(self, question: str, hmo: str) -> tuple[str, list[dict]]:
        """Use exact source text for public contact details without a tier."""
        with closing(open_index(self.source_dir, self.index_path,
                                self.embedding_deployment)) as db:
            hits = search(db, question, hmo, None, None, mode="bm25", limit=1)
            if hits:
                record = hits[0].record
                citation = {
                    "source_id": record.source_id, "source_file": record.source_file,
                    "source_row": record.source_row, "service": record.service,
                    "hmo": record.hmo, "tier": None, "excerpt": record.benefit,
                }
            else:
                row = db.execute(
                    "SELECT source_id, source_file, source_row, service, hmo, tier, benefit "
                    "FROM records WHERE kind='contact' AND hmo=? "
                    "ORDER BY source_id LIMIT 1", (hmo,)).fetchone()
                if row is None:
                    return _no_evidence(question), []
                citation = dict(zip(
                    ("source_id", "source_file", "source_row", "service", "hmo",
                     "tier", "excerpt"), row, strict=True))
        listed_number = re.search(r"(?<!\d)\d{4}\*(?!\d)", citation["excerpt"])
        if listed_number and re.search(r"טלפון|phone|call|number", question, re.I):
            logger.info("contact_source_answer", extra={
                "event": "contact_source_answer", "phase": "collect",
                "request_id": request_id_var.get(), "trace_id": trace_id(),
                "source_ids": [citation["source_id"]],
            })
            number = listed_number.group()
            reply = (f"מספר הטלפון של {hmo}: {number} [1]" if any(
                "\u0590" <= char <= "\u05ff" for char in question
            ) else f"The listed phone number for {hmo} is {number} [1]")
            return reply, [citation]

        try:
            reply, citations = await self.answer(question, hmo, None, [])
            if citations:
                return reply, citations
        except GroundingError:
            pass
        logger.warning("contact_source_fallback", extra={
            "event": "contact_source_fallback", "phase": "collect",
            "request_id": request_id_var.get(), "trace_id": trace_id(),
            "source_ids": [citation["source_id"]],
        })
        prefix = "פרטי הקשר במקור שסופק: " if any(
            "\u0590" <= char <= "\u05ff" for char in question
        ) else "Contact details in the supplied source: "
        return f"{prefix}{citation['excerpt']} [1]", [citation]

    def source(self, source_id: str) -> dict | None:
        with closing(open_index(self.source_dir, self.index_path,
                                self.embedding_deployment)) as db:
            row = db.execute("SELECT source_id, source_file, source_row, service, "
                             "hmo, tier, benefit FROM records WHERE source_id=?",
                             (source_id,)).fetchone()
        return dict(zip(("source_id", "source_file", "source_row", "service",
                         "hmo", "tier", "excerpt"), row, strict=True)) if row else None
