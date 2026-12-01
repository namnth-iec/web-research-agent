"""
Vector Store Service - Qdrant for agent long-term memory.
"""

import uuid
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, FieldCondition, Filter, MatchValue, PointIdsList, PointStruct, VectorParams

from config import QDRANT_HOST, QDRANT_PORT, MEMORY_COLLECTION, EMBEDDING_DIM

_client = None


def _get_client():
    global _client
    if _client is None:
        _client = QdrantClient(host=QDRANT_HOST, port=QDRANT_PORT)
    return _client


def ensure_collection():
    client = _get_client()
    collections = [c.name for c in client.get_collections().collections]
    if MEMORY_COLLECTION not in collections:
        client.create_collection(
            collection_name=MEMORY_COLLECTION,
            vectors_config=VectorParams(size=EMBEDDING_DIM, distance=Distance.COSINE),
        )


def save_memory(text: str, embedding: list[float], metadata: dict = None, point_id: str = None):
    """Save a single memory entry to the vector store. Cùng point_id thì ghi đè (upsert)."""
    ensure_collection()
    payload = {"text": text}
    if metadata:
        payload.update(metadata)

    point = PointStruct(
        id=point_id or str(uuid.uuid4()),
        vector=embedding,
        payload=payload,
    )
    _get_client().upsert(collection_name=MEMORY_COLLECTION, points=[point])


def _where(where: dict | None) -> Filter | None:
    """{"scope": "fpt.com.vn", "category": "fact"} → mọi field phải khớp đúng."""
    return Filter(must=[FieldCondition(key=k, match=MatchValue(value=v)) for k, v in where.items()]) if where else None


def search_memory(query_vector: list[float], top_k: int = 5, where: dict | None = None) -> list[dict]:
    """Search memory by semantic similarity."""
    ensure_collection()
    results = _get_client().query_points(
        collection_name=MEMORY_COLLECTION,
        query=query_vector,
        query_filter=_where(where),
        limit=top_k,
        with_payload=True,
    )
    return [
        {
            "id": str(point.id),
            "text": point.payload.get("text", ""),
            "score": point.score,
            "metadata": {
                k: v for k, v in point.payload.items() if k != "text"
            },
        }
        for point in results.points
    ]


def list_all_memories(limit: int = 100, where: dict | None = None) -> list[dict]:
    """List all stored memories."""
    ensure_collection()
    results = _get_client().scroll(
        collection_name=MEMORY_COLLECTION,
        scroll_filter=_where(where),
        limit=limit,
        with_payload=True,
        with_vectors=False,
    )
    return [
        {
            "id": str(point.id),
            "text": point.payload.get("text", ""),
            "metadata": {
                k: v for k, v in point.payload.items() if k != "text"
            },
        }
        for point in results[0]
    ]


def delete_memories(ids: list[str]):
    ensure_collection()
    _get_client().delete(collection_name=MEMORY_COLLECTION, points_selector=PointIdsList(points=ids))


def clear_memory():
    """Clear all memory."""
    collections = [c.name for c in _get_client().get_collections().collections]
    if MEMORY_COLLECTION in collections:
        _get_client().delete_collection(collection_name=MEMORY_COLLECTION)
