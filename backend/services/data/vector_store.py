"""Vector store interface and ChromaDB implementation.

Provides storage and similarity search for document chunks.
Designed behind an abstract interface for future swap-out (e.g., Qdrant).
"""

from abc import ABC, abstractmethod
import logging
from typing import Any, Dict, List, Optional
import os
import threading

# Lazy-loaded inside ChromaVectorStore.__init__ to keep startup RSS low (~17-80 MB saved)
# when VECTOR_STORE_BACKEND=pgvector on memory-constrained Render Free instances.
chromadb = None

from services.ai.rag.chunker import Chunk

logger = logging.getLogger(__name__)


class BaseVectorStore(ABC):
    """Abstract interface for a vector database."""

    @abstractmethod
    def add_chunks(
        self, chunks: List[Chunk], embeddings: List[List[float]], user_id: Optional[str] = None
    ) -> None:
        """Insert chunks and their vector embeddings into the database, tagged with user_id."""
        pass

    @abstractmethod
    def search(
        self, query_embedding: List[float], dataset_id: str, user_id: Optional[str] = None, top_k: int = 5
    ) -> List[Dict[str, Any]]:
        """Search the database for similar chunks, scoped by dataset_id and user_id."""
        pass

    @abstractmethod
    def delete_dataset(self, dataset_id: str, user_id: Optional[str] = None) -> bool:
        """Delete all chunks associated with a dataset_id (scoped to user_id if provided)."""
        pass

    @abstractmethod
    def count_vectors(self, dataset_id: str, user_id: Optional[str] = None) -> int:
        """Count the number of chunks for a dataset_id (scoped to user_id if provided)."""
        pass

    @abstractmethod
    def dataset_exists(self, dataset_id: str, user_id: Optional[str] = None) -> bool:
        """Check if any chunks exist for a dataset_id (scoped to user_id if provided)."""
        pass


class ChromaVectorStore(BaseVectorStore):
    """Vector store using local ChromaDB."""

    def __init__(self, collection_name: str = "datalens_rag_v2", persist_directory: str = None):
        global chromadb
        if chromadb is None:
            try:
                import chromadb as _chromadb
                chromadb = _chromadb
            except ImportError as exc:
                raise RuntimeError("chromadb is not installed.") from exc

        if not persist_directory:
            try:
                from backend.config import settings
                persist_directory = settings.chroma_persist_dir
            except ImportError:
                try:
                    from config import settings
                    persist_directory = settings.chroma_persist_dir
                except ImportError:
                    persist_directory = "./chroma_db"

        # Ensure directory exists
        os.makedirs(persist_directory, exist_ok=True)
        
        self._lock = threading.Lock()
        self.client = chromadb.PersistentClient(path=persist_directory)
        self.collection = self.client.get_or_create_collection(name=collection_name)
        logger.info("ChromaVectorStore initialized at '%s' with collection '%s'", persist_directory, collection_name)

    def add_chunks(
        self, chunks: List[Chunk], embeddings: List[List[float]], user_id: Optional[str] = None
    ) -> None:
        if not chunks or not embeddings:
            return
        
        if len(chunks) != len(embeddings):
            raise ValueError("Mismatched number of chunks and embeddings.")

        ids = [chunk.chunk_id for chunk in chunks]
        documents = [chunk.text for chunk in chunks]
        # Chroma requires metadata values to be str, int, float, or bool.
        # We must stringify lists or dicts in metadata (e.g., column_names).
        metadatas = []
        for chunk in chunks:
            clean_meta = {}
            for k, v in chunk.metadata.items():
                if isinstance(v, (str, int, float, bool)):
                    clean_meta[k] = v
                elif isinstance(v, list):
                    clean_meta[k] = ", ".join([str(item) for item in v])
                else:
                    clean_meta[k] = str(v)
            if user_id is not None:
                clean_meta["user_id"] = str(user_id)
            metadatas.append(clean_meta)

        with self._lock:
            try:
                self.collection.upsert(
                    ids=ids,
                    embeddings=embeddings,
                    documents=documents,
                    metadatas=metadatas
                )
            except Exception as e:
                if "dimension" in str(e).lower():
                    try:
                        existing_count = self.collection.count()
                    except Exception as count_err:
                        logger.error(
                            "Dimension mismatch in ChromaDB collection '%s' (%s), but failed to verify collection count: %s. "
                            "Refusing destructive recovery.",
                            self.collection.name,
                            e,
                            count_err,
                        )
                        raise ValueError(
                            f"Embedding dimension mismatch in collection '{self.collection.name}', but collection count "
                            f"could not be verified ({count_err}). Destructive recovery was refused to prevent data loss."
                        ) from count_err

                    if existing_count == 0:
                        logger.info(
                            "Dimension mismatch on empty ChromaDB collection '%s'. Resetting collection for new dimensions...",
                            self.collection.name,
                        )
                        self.client.delete_collection(self.collection.name)
                        self.collection = self.client.get_or_create_collection(name=self.collection.name)
                        self.collection.upsert(
                            ids=ids,
                            embeddings=embeddings,
                            documents=documents,
                            metadatas=metadatas
                        )
                    else:
                        logger.error(
                            "Dimension mismatch in ChromaDB collection '%s' (%s). "
                            "Collection contains %d existing vectors; refusing to wipe collection.",
                            self.collection.name,
                            e,
                            existing_count,
                        )
                        raise ValueError(
                            f"Embedding dimension mismatch: cannot insert chunks into collection '{self.collection.name}' "
                            f"which already contains {existing_count} vectors of a different dimensionality. ({e})"
                        ) from e
                else:
                    raise
            logger.info("Inserted %d chunks into ChromaDB.", len(chunks))

    def search(
        self, query_embedding: List[float], dataset_id: str, user_id: Optional[str] = None, top_k: int = 5
    ) -> List[Dict[str, Any]]:
        where_filter: Dict[str, Any]
        if user_id is not None:
            where_filter = {"$and": [{"dataset_id": dataset_id}, {"user_id": str(user_id)}]}
        else:
            where_filter = {"dataset_id": dataset_id}

        try:
            results = self.collection.query(
                query_embeddings=[query_embedding],
                n_results=top_k,
                where=where_filter,
            )
        except Exception as e:
            if "dimension" in str(e).lower():
                logger.warning(
                    "Dimension mismatch during ChromaDB search in collection '%s' (%s). Returning empty results.",
                    self.collection.name,
                    e,
                )
                return []
            raise

        matches = []
        if results and results.get("ids") and results["ids"][0]:
            for i in range(len(results["ids"][0])):
                matches.append({
                    "id": results["ids"][0][i],
                    "document": results["documents"][0][i],
                    "metadata": results["metadatas"][0][i],
                    "distance": results["distances"][0][i] if "distances" in results and results["distances"] else 0.0
                })
        return matches

    def delete_dataset(self, dataset_id: str, user_id: Optional[str] = None) -> bool:
        where_filter: Dict[str, Any]
        if user_id is not None:
            where_filter = {"$and": [{"dataset_id": dataset_id}, {"user_id": str(user_id)}]}
        else:
            where_filter = {"dataset_id": dataset_id}

        with self._lock:
            try:
                self.collection.delete(where=where_filter)
                logger.info("Deleted chunks for dataset_id '%s' (user: %s) from ChromaDB.", dataset_id, user_id)
                return True
            except Exception as e:
                logger.error("Failed to delete dataset_id '%s' from ChromaDB: %s", dataset_id, e)
                return False

    def count_vectors(self, dataset_id: str, user_id: Optional[str] = None) -> int:
        where_filter: Dict[str, Any]
        if user_id is not None:
            where_filter = {"$and": [{"dataset_id": dataset_id}, {"user_id": str(user_id)}]}
        else:
            where_filter = {"dataset_id": dataset_id}

        try:
            results = self.collection.get(where=where_filter, include=[])
            if results and "ids" in results:
                return len(results["ids"])
            return 0
        except Exception as e:
            logger.error("Failed to count vectors for dataset_id '%s': %s", dataset_id, e)
            return 0

    def dataset_exists(self, dataset_id: str, user_id: Optional[str] = None) -> bool:
        return self.count_vectors(dataset_id, user_id=user_id) > 0


import sys
import threading

_global_vector_store = None
_vector_store_lock = threading.Lock()


def reset_vector_store() -> None:
    """Reset and cleanly close the cached global vector store singleton (used in tests/shutdown)."""
    global _global_vector_store
    with _vector_store_lock:
        store = _global_vector_store
        _global_vector_store = None
    if store is not None and hasattr(store, "close"):
        try:
            store.close()
        except Exception:
            pass


def get_vector_store() -> BaseVectorStore:
    """Get the global application-scoped vector store instance (thread-safe).

    Selects `PgVectorStore` when `VECTOR_STORE_BACKEND=pgvector` (zero-cost persistent
    Supabase PostgreSQL vectors with zero ChromaDB memory overhead) and defaults to
    `ChromaVectorStore` for local development and existing tests.
    """
    global _global_vector_store
    if _global_vector_store is not None:
        return _global_vector_store
    with _vector_store_lock:
        if _global_vector_store is None:
            backend_choice = os.getenv("VECTOR_STORE_BACKEND", "").strip().lower()
            if not backend_choice:
                try:
                    from backend.config import settings
                    backend_choice = getattr(settings, "vector_store_backend", "chroma")
                except ImportError:
                    try:
                        from config import settings
                        backend_choice = getattr(settings, "vector_store_backend", "chroma")
                    except ImportError:
                        backend_choice = "chroma"

            if backend_choice == "pgvector":
                try:
                    from services.data.pgvector_store import PgVectorStore
                except ImportError:
                    from backend.services.data.pgvector_store import PgVectorStore
                _global_vector_store = PgVectorStore()
            else:
                _global_vector_store = ChromaVectorStore()
        return _global_vector_store


if __name__ in sys.modules:
    sys.modules["backend.services.data.vector_store"] = sys.modules[__name__]
    sys.modules["services.data.vector_store"] = sys.modules[__name__]
