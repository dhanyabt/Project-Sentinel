"""Adaptive RAG over pgvector / SQLAlchemy with learned per-document weights."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from app.embeddings import EmbeddingService, cosine_similarity
from app.models import RCADocument

logger = logging.getLogger("backend.rag")


@dataclass
class RetrievedDoc:
    doc_id: int
    title: str
    content: str
    service: str
    incident_type: str
    source: str
    recommended_action: str
    similarity: float
    weight: float
    reranked_score: float
    success_count: int
    failure_count: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "doc_id": self.doc_id,
            "title": self.title,
            "content": self.content,
            "service": self.service,
            "incident_type": self.incident_type,
            "source": self.source,
            "recommended_action": self.recommended_action,
            "similarity": round(self.similarity, 4),
            "weight": round(self.weight, 4),
            "reranked_score": round(self.reranked_score, 4),
            "success_count": self.success_count,
            "failure_count": self.failure_count,
        }


class AdaptiveRAG:
    """Retrieves top-k similar past RCAs/runbooks and re-ranks by learned document weight."""

    def __init__(self, embedder: EmbeddingService | None = None) -> None:
        self.embedder = embedder or EmbeddingService()

    def add_document(
        self,
        db: Session,
        title: str,
        content: str,
        service: str,
        incident_type: str,
        recommended_action: str,
        source: str = "runbook",
        initial_weight: float = 1.0,
    ) -> RCADocument:
        embedding = self.embedder.embed_text(f"{title} {service} {incident_type} {content}")
        doc = RCADocument(
            title=title,
            content=content,
            service=service,
            incident_type=incident_type,
            source=source,
            recommended_action=recommended_action,
            weight=initial_weight,
            embedding_json=embedding,
        )
        db.add(doc)
        db.commit()
        db.refresh(doc)
        return doc

    def retrieve(self, db: Session, query_text: str, service: str | None = None, top_k: int = 4) -> list[RetrievedDoc]:
        query_vec = self.embedder.embed_text(query_text)
        docs = db.query(RCADocument).all()
        scored: list[RetrievedDoc] = []

        for doc in docs:
            sim = cosine_similarity(query_vec, doc.embedding_json or [])
            # Boost exact service match slightly while preserving semantic similarity
            service_bonus = 0.08 if service and doc.service == service else 0.0
            base_sim = max(0.0, sim + service_bonus)
            reranked = base_sim * max(0.2, min(3.0, doc.weight))
            scored.append(
                RetrievedDoc(
                    doc_id=doc.id,
                    title=doc.title,
                    content=doc.content,
                    service=doc.service,
                    incident_type=doc.incident_type,
                    source=doc.source,
                    recommended_action=doc.recommended_action,
                    similarity=min(1.0, base_sim),
                    weight=doc.weight,
                    reranked_score=reranked,
                    success_count=doc.success_count,
                    failure_count=doc.failure_count,
                )
            )

        scored.sort(key=lambda d: d.reranked_score, reverse=True)
        return scored[:top_k]

    def update_document_weight(self, db: Session, doc_id: int | None, success: bool) -> float | None:
        if doc_id is None:
            return None
        doc = db.get(RCADocument, doc_id)
        if not doc:
            return None
        if success:
            doc.success_count += 1
            doc.weight = round(min(2.5, doc.weight * 1.15 + 0.05), 4)
        else:
            doc.failure_count += 1
            doc.weight = round(max(0.25, doc.weight * 0.80), 4)
        db.commit()
        db.refresh(doc)
        return doc.weight
