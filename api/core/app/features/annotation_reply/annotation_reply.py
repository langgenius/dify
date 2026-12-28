import logging
from typing import cast

from sqlalchemy.orm import Session

from configs import dify_config
from core.app.entities.app_invoke_entities import InvokeFrom
from core.db.session_factory import session_factory
from core.rag.datasource.vdb.vector_factory import Vector
from core.rag.index_processor.constant.index_type import IndexTechniqueType
from models.dataset import Dataset
from models.enums import CollectionBindingType, ConversationFromSource
from models.model import (
    AnnotationReplyEnabledConfig,
    App,
    AppMode,
    Message,
    MessageAnnotation,
    load_annotation_reply_config,
)
from repositories.conversation_access import ConversationAccessDeniedError, require_web_message_owner
from repositories.knowledge.dataset_read_repository import get_or_create_dataset_collection_binding
from services.annotation_service import AppAnnotationService

logger = logging.getLogger(__name__)


class AnnotationReplyFeature:
    def query(
        self,
        app_record: App,
        message: Message,
        query: str,
        user_id: str,
        invoke_from: InvokeFrom,
        *,
        session: Session,
    ) -> MessageAnnotation | None:
        """Return the closest annotation reply and record a hit in ``session``.

        The setting, collection-binding and vector-type lookups run in a session of their own, closed
        before the index is opened and searched: that waits on the vector store and the embedding
        model, and resolving the model opens further sessions. ``session`` is the caller's and is
        only used after a hit, for the annotation lookup and the hit-history write; its transaction
        cleanup remains the caller's responsibility. Vector-search failures are logged and return
        ``None``.
        """
        with session_factory.create_session() as lookup_session:
            try:
                annotation_reply_config = load_annotation_reply_config(lookup_session, app_record.id)
            except ValueError:
                return None

            if not annotation_reply_config["enabled"]:
                return None
            enabled_config = cast(AnnotationReplyEnabledConfig, annotation_reply_config)

            try:
                score_threshold = enabled_config["score_threshold"] or 1
                embedding_provider_name = enabled_config["embedding_model"]["embedding_provider_name"]
                embedding_model_name = enabled_config["embedding_model"]["embedding_model_name"]

                dataset_collection_binding = get_or_create_dataset_collection_binding(
                    lookup_session,
                    provider_name=embedding_provider_name,
                    model_name=embedding_model_name,
                    collection_type=CollectionBindingType.ANNOTATION,
                )

                dataset = Dataset(
                    id=app_record.id,
                    tenant_id=app_record.tenant_id,
                    indexing_technique=IndexTechniqueType.HIGH_QUALITY,
                    embedding_model_provider=embedding_provider_name,
                    embedding_model=embedding_model_name,
                    collection_binding_id=dataset_collection_binding.id,
                )

                vector_type = Vector.resolve_vector_type(
                    dataset,
                    session=lookup_session,
                    vector_store=dify_config.VECTOR_STORE,
                    whitelist_enabled=dify_config.VECTOR_STORE_WHITELIST_ENABLE is True,
                )
                # ``get_or_create_dataset_collection_binding`` creates the binding when there is none yet.
                lookup_session.commit()
            except Exception:
                logger.warning("Query annotation failed.", exc_info=True)
                return None

        try:
            # Opening the index connects to the vector store, so it also happens after the lookup session.
            vector = Vector(
                dataset, attributes=["doc_id", "annotation_id", "app_id"], session=None, vector_type=vector_type
            )
            documents = vector.search_by_vector(
                query=query, top_k=1, score_threshold=score_threshold, filter={"group_id": [dataset.id]}
            )

            if documents and documents[0].metadata:
                annotation_id = documents[0].metadata["annotation_id"]
                score = documents[0].metadata["score"]
                annotation = AppAnnotationService.get_annotation_by_id(annotation_id, session=session)
                if annotation:
                    if invoke_from in {InvokeFrom.SERVICE_API, InvokeFrom.WEB_APP}:
                        from_source = ConversationFromSource.API
                    else:
                        from_source = ConversationFromSource.CONSOLE

                    # insert annotation history
                    if (
                        invoke_from == InvokeFrom.WEB_APP
                        and app_record.mode == AppMode.CHAT
                        and dify_config.WEBAPP_ACCOUNT_PASSPORT_ENABLED
                    ):
                        require_web_message_owner(
                            session,
                            tenant_id=app_record.tenant_id,
                            app_id=app_record.id,
                            end_user_id=user_id,
                            message_id=message.id,
                        )
                    AppAnnotationService.add_annotation_history(
                        annotation.id,
                        app_record.id,
                        annotation.question_text,
                        annotation.content,
                        query,
                        user_id,
                        message.id,
                        from_source,
                        score,
                        session=session,
                    )

                    return annotation
        except ConversationAccessDeniedError:
            raise
        except Exception:
            logger.warning("Query annotation failed.", exc_info=True)
            return None

        return None
