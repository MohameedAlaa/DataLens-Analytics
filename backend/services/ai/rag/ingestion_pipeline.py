"""Ingestion pipeline coordinator for RAG architecture.

Coordinates the document loading, chunking, embedding, and vector insertion
as an asynchronous background task. Updates the DatasetManager with indexing status.
"""

import asyncio
from datetime import datetime, timezone
import inspect
import logging
from typing import Any, Callable, Dict, Optional
import pandas as pd

try:
    from dataset_manager import apply_guarded_dataset_update, check_dataset_live_in_db
except ImportError:
    from backend.dataset_manager import apply_guarded_dataset_update, check_dataset_live_in_db

from services.data.document_loader import DatasetDocumentLoader
from services.ai.rag.chunker import TokenRowChunker

logger = logging.getLogger(__name__)


class IngestionPipeline:
    """Coordinates the ingestion steps for a newly uploaded dataset."""

    def __init__(self):
        # We lazily initialize these or inject them. For now, simple instantiation.
        self.document_loader = DatasetDocumentLoader()
        self.chunker = TokenRowChunker(min_tokens=300, max_tokens=600)
        self.embedding_service = None
        self.vector_store = None

        # Avoid loading models blocking the main thread if possible,
        # but for simplicity in V1 we initialize on first use or in background.

    def _ensure_services_initialized(self):
        from services.ai.embeddings.embedding_service import get_embedding_service
        from services.data.vector_store import get_vector_store

        if self.embedding_service is None:
            logger.info("Retrieving global Embedding Service...")
            self.embedding_service = get_embedding_service()
        if self.vector_store is None:
            logger.info("Retrieving global Vector Store...")
            self.vector_store = get_vector_store()

    def _compensate_vectors_sync(self, dataset_id: str, user_id: Optional[str]) -> None:
        if self.vector_store is None:
            return
        try:
            self.vector_store.delete_dataset(dataset_id, user_id=user_id)
        except Exception as exc:
            logger.warning(
                "Compensating vector cleanup failed for deleted dataset '%s': %s",
                dataset_id,
                exc,
            )

    def run_ingestion(
        self,
        dataset_id: str,
        df: pd.DataFrame,
        filename: str,
        dataset_manager,
        user_id: Optional[str] = None,
    ) -> None:
        """Run the ingestion pipeline synchronously (for legacy/sync callers), failing closed on deletion."""
        try:
            logger.info("Dataset Ingestion Started for '%s' (user_id: %s)", dataset_id, user_id)
            if not dataset_manager.exists(dataset_id, user_id=user_id):
                logger.info("Dataset '%s' was deleted before ingestion started; aborting.", dataset_id)
                return
            if dataset_manager.update_indexing_status(dataset_id, "PROCESSING", user_id=user_id) is False:
                logger.info("Dataset '%s' disappeared before PROCESSING update; aborting.", dataset_id)
                return

            self._ensure_services_initialized()

            # 1. Document Loader
            logger.info("Dataset Loading Started for '%s'", dataset_id)
            documents = self.document_loader.load(
                source=df, dataset_id=dataset_id, filename=filename, user_id=user_id
            )
            logger.info("Dataset Loaded: %d documents created.", len(documents))

            if not dataset_manager.exists(dataset_id, user_id=user_id):
                logger.info("Dataset '%s' was deleted during document loading; aborting.", dataset_id)
                return

            # 2. Chunker
            logger.info("Chunking Started for '%s'", dataset_id)
            chunks = self.chunker.chunk(documents)
            logger.info("Chunks Created: %d chunks for dataset '%s'", len(chunks), dataset_id)

            if not chunks:
                logger.warning("No chunks created for dataset '%s'. Completing early.", dataset_id)
                dataset_manager.update_indexing_status(dataset_id, "READY", user_id=user_id)
                return

            if not dataset_manager.exists(dataset_id, user_id=user_id):
                logger.info("Dataset '%s' was deleted during chunking; aborting.", dataset_id)
                return

            # 3. Embedding
            logger.info("Embedding Started for '%s' (%d chunks)", dataset_id, len(chunks))
            chunk_texts = [chunk.text for chunk in chunks]
            embeddings = self.embedding_service.embed_documents(chunk_texts)
            logger.info("Embedding Completed for '%s'", dataset_id)

            # 4. Vector Store Insert
            if not dataset_manager.exists(dataset_id, user_id=user_id):
                logger.info("Dataset '%s' was deleted during embedding; aborting vector insert.", dataset_id)
                self._compensate_vectors_sync(dataset_id, user_id)
                return

            logger.info("Vector Store Insert Started for '%s'", dataset_id)
            self.vector_store.delete_dataset(dataset_id, user_id=user_id)
            self.vector_store.add_chunks(chunks, embeddings, user_id=user_id)
            logger.info("Vector Store Inserted for '%s'", dataset_id)

            if not dataset_manager.exists(dataset_id, user_id=user_id):
                logger.info("Dataset '%s' was deleted during vector insertion; rolling back vectors.", dataset_id)
                self._compensate_vectors_sync(dataset_id, user_id)
                return

            # 5. Index Verification
            vector_count = self.vector_store.count_vectors(dataset_id, user_id=user_id)
            if vector_count == 0:
                raise RuntimeError("Index verification failed: 0 vectors found in Chroma after insertion.")
            elif vector_count != len(chunks):
                logger.warning("Index verification mismatch: inserted %d chunks but found %d vectors in Chroma.", len(chunks), vector_count)
            else:
                logger.info("Index verified: %d vectors successfully stored.", vector_count)

            # Atomic combined metadata update (never recreates deleted files)
            final_updates = {
                "embedding_model": "gemini-embedding-001",
                "embedding_dimension": 768,
                "chunk_count": len(chunks),
                "vector_count": vector_count,
                "indexed_at": datetime.now(timezone.utc).isoformat(),
                "index_version": "1.0",
                "user_id": str(user_id) if user_id else None,
                "indexing_status": "READY",
            }
            if dataset_manager.update_rag_metadata(dataset_id, final_updates, user_id=user_id) is False:
                logger.info("Dataset '%s' was deleted before final metadata commit; rolling back vectors.", dataset_id)
                self._compensate_vectors_sync(dataset_id, user_id)
                return
            logger.info("Index Ready for dataset '%s' (user: %s)", dataset_id, user_id)

        except Exception as e:
            logger.exception("Ingestion failed for dataset '%s': %s", dataset_id, e)
            if dataset_manager.exists(dataset_id, user_id=user_id):
                dataset_manager.update_indexing_status(dataset_id, "FAILED", user_id=user_id)

    async def run_ingestion_async(
        self,
        dataset_id: str,
        df: pd.DataFrame,
        filename: str,
        dataset_manager: Any,
        user_id: Optional[str] = None,
        *,
        session_factory: Optional[Any] = None,
        pre_persist_hook: Optional[Callable[[], Any]] = None,
        in_lock_hook: Optional[Callable[[], Any]] = None,
    ) -> Dict[str, Any]:
        """Async ingestion synchronized with PostgreSQL Lock 2001 SHARED and tombstone checks (DEF-OR-02 / DEF-OR-03).

        Heavy work (document loading, chunking, embeddings, vector insertion) executes outside
        advisory locks. Every DB status and `.meta.json` persistence step acquires Lock 2001 SHARED,
        verifies Dataset existence + absence of DatasetStorageTombstone, and never recreates
        deleted files.
        """
        try:
            logger.info("Async Dataset Ingestion Started for '%s' (user_id: %s)", dataset_id, user_id)
            started_ok = await apply_guarded_dataset_update(
                session_factory=session_factory,
                dataset_id=dataset_id,
                user_id=user_id,
                dataset_manager=dataset_manager,
                metadata_updates={"indexing_status": "PROCESSING"},
                db_indexing_status="PROCESSING",
            )
            if not started_ok:
                logger.info(
                    "Dataset '%s' missing or logically deleted before ingestion started; aborting.",
                    dataset_id,
                )
                return {"status": "aborted_deleted", "dataset_id": dataset_id}

            await asyncio.to_thread(self._ensure_services_initialized)

            # 1. Document Loader & Chunker off event loop
            documents = await asyncio.to_thread(
                self.document_loader.load,
                source=df,
                dataset_id=dataset_id,
                filename=filename,
                user_id=user_id,
            )
            if not await check_dataset_live_in_db(
                session_factory=session_factory,
                dataset_id=dataset_id,
                user_id=user_id,
                dataset_manager=dataset_manager,
            ):
                logger.info("Dataset '%s' deleted during document loading; aborting.", dataset_id)
                return {"status": "aborted_deleted", "dataset_id": dataset_id}

            chunks = await asyncio.to_thread(self.chunker.chunk, documents)
            if not chunks:
                if pre_persist_hook is not None:
                    hook_res = pre_persist_hook()
                    if inspect.isawaitable(hook_res):
                        await hook_res
                committed_empty = await apply_guarded_dataset_update(
                    session_factory=session_factory,
                    dataset_id=dataset_id,
                    user_id=user_id,
                    dataset_manager=dataset_manager,
                    metadata_updates={"indexing_status": "READY"},
                    db_indexing_status="READY",
                    pre_write_hook=in_lock_hook,
                )
                if not committed_empty:
                    return {"status": "aborted_deleted", "dataset_id": dataset_id}
                return {"status": "ready", "dataset_id": dataset_id, "chunks": 0, "vectors": 0}

            # 2. Embedding generation outside DB lock
            chunk_texts = [chunk.text for chunk in chunks]
            embeddings = await asyncio.to_thread(self.embedding_service.embed_documents, chunk_texts)

            if pre_persist_hook is not None:
                hook_res = pre_persist_hook()
                if inspect.isawaitable(hook_res):
                    await hook_res

            # 3. Pre-vector tombstone & ownership verification
            if not await check_dataset_live_in_db(
                session_factory=session_factory,
                dataset_id=dataset_id,
                user_id=user_id,
                dataset_manager=dataset_manager,
            ):
                logger.info("Dataset '%s' deleted before vector persistence; aborting.", dataset_id)
                await asyncio.to_thread(self._compensate_vectors_sync, dataset_id, user_id)
                return {"status": "aborted_deleted", "dataset_id": dataset_id, "compensated_vectors": True}

            # 4. Vector Store Insert outside Lock 2001
            await asyncio.to_thread(self.vector_store.delete_dataset, dataset_id, user_id=user_id)
            await asyncio.to_thread(self.vector_store.add_chunks, chunks, embeddings, user_id=user_id)
            vector_count = await asyncio.to_thread(self.vector_store.count_vectors, dataset_id, user_id=user_id)
            if vector_count == 0:
                raise RuntimeError("Index verification failed: 0 vectors found in Chroma after insertion.")
            if vector_count != len(chunks):
                logger.warning(
                    "Index verification mismatch: inserted %d chunks but found %d vectors in Chroma.",
                    len(chunks),
                    vector_count,
                )

            # 5. Final guarded metadata + PostgreSQL READY commit under Lock 2001 SHARED
            final_meta_updates = {
                "embedding_model": "gemini-embedding-001",
                "embedding_dimension": 768,
                "chunk_count": len(chunks),
                "vector_count": vector_count,
                "indexed_at": datetime.now(timezone.utc).isoformat(),
                "index_version": "1.0",
                "user_id": str(user_id) if user_id else None,
                "indexing_status": "READY",
            }
            committed = await apply_guarded_dataset_update(
                session_factory=session_factory,
                dataset_id=dataset_id,
                user_id=user_id,
                dataset_manager=dataset_manager,
                metadata_updates=final_meta_updates,
                db_indexing_status="READY",
                pre_write_hook=in_lock_hook,
            )
            if not committed:
                logger.info(
                    "Dataset '%s' was deleted before final READY commit; rolling back vectors without touching disk.",
                    dataset_id,
                )
                await asyncio.to_thread(self._compensate_vectors_sync, dataset_id, user_id)
                return {"status": "aborted_deleted", "dataset_id": dataset_id, "compensated_vectors": True}

            logger.info("Async Index Ready for dataset '%s' (user: %s)", dataset_id, user_id)
            return {
                "status": "ready",
                "dataset_id": dataset_id,
                "chunks": len(chunks),
                "vectors": vector_count,
            }

        except Exception as exc:
            logger.exception("Async ingestion failed for dataset '%s': %s", dataset_id, exc)
            try:
                failed_ok = await apply_guarded_dataset_update(
                    session_factory=session_factory,
                    dataset_id=dataset_id,
                    user_id=user_id,
                    dataset_manager=dataset_manager,
                    metadata_updates={
                        "indexing_status": "FAILED",
                        "indexing_error": str(exc)[:500],
                    },
                    db_indexing_status="FAILED",
                )
                if not failed_ok:
                    await asyncio.to_thread(self._compensate_vectors_sync, dataset_id, user_id)
                    return {"status": "aborted_deleted", "dataset_id": dataset_id}
            except Exception as update_exc:
                logger.warning("Failed persisting FAILED indexing status for '%s': %s", dataset_id, update_exc)
            return {"status": "failed", "dataset_id": dataset_id, "error": str(exc)}


# Singleton instance
ingestion_pipeline = IngestionPipeline()
