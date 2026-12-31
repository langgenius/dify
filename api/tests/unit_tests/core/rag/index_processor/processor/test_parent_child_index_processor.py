from unittest.mock import Mock, patch

import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from core.rag.entities import ParentMode, Rule, Segmentation
from core.rag.index_processor.constant.doc_type import DocType
from core.rag.index_processor.constant.index_type import IndexTechniqueType
from core.rag.index_processor.processor.parent_child_index_processor import ParentChildIndexProcessor
from core.rag.models.document import (
    AttachmentDocument,
    ChildDocument,
    Document,
    ParentChildChunk,
    ParentChildStructureChunk,
)
from graphon.file import File, FileTransferMethod, FileType
from models.account import Account
from models.dataset import ChildChunk, Dataset, DatasetProcessRule, DocumentCreatedFrom, DocumentSegment
from models.dataset import Document as DatasetDocument
from models.enums import DataSourceType, ProcessRuleMode
from tests.helpers.unit.config_override import config_overrides_context


def _ignore_created_file(file_id: str) -> None:
    del file_id


class TestParentChildIndexProcessor:
    session: Session

    @pytest.fixture(autouse=True)
    def _inject_sqlite_session(self, sqlite_session: Session) -> None:
        self.session = sqlite_session

    @pytest.fixture
    def processor(self) -> ParentChildIndexProcessor:
        return ParentChildIndexProcessor()

    @pytest.fixture
    def dataset(self) -> Dataset:
        dataset = Dataset(
            id="dataset-1",
            tenant_id="tenant-1",
            name="Dataset",
            created_by="user-1",
            indexing_technique=IndexTechniqueType.HIGH_QUALITY,
            is_multimodal=True,
        )
        self.session.add(dataset)
        self.session.flush()
        return dataset

    @pytest.fixture
    def dataset_document(self, dataset: Dataset) -> DatasetDocument:
        document = DatasetDocument(
            id="doc-1",
            tenant_id=dataset.tenant_id,
            dataset_id=dataset.id,
            position=1,
            data_source_type=DataSourceType.UPLOAD_FILE,
            batch="batch-1",
            name="Document",
            created_from=DocumentCreatedFrom.API,
            created_by="user-1",
        )
        self.session.add(document)
        self.session.flush()
        return document

    @staticmethod
    def _process_rule(parent_mode: str) -> dict[str, object]:
        rules: dict[str, object] = {
            "parent_mode": parent_mode,
            "subchunk_segmentation": {"max_tokens": 200, "chunk_overlap": 10, "separator": ";"},
        }
        # Full-doc mode needs no parent segmentation.
        if parent_mode == "paragraph":
            rules["segmentation"] = {"max_tokens": 200, "chunk_overlap": 10, "separator": "\n"}
        return {"mode": "hierarchical", "rules": rules}

    def _add_segment(
        self, *, tenant_id: str, dataset_id: str, node_id: str, child_node_ids: list[str]
    ) -> DocumentSegment:
        segment = DocumentSegment(
            tenant_id=tenant_id,
            dataset_id=dataset_id,
            document_id="doc-1",
            position=1,
            content="parent",
            word_count=1,
            tokens=1,
            created_by="user-1",
            index_node_id=node_id,
        )
        self.session.add(segment)
        self.session.flush()
        self.session.add_all(
            [
                ChildChunk(
                    tenant_id=tenant_id,
                    dataset_id=dataset_id,
                    document_id="doc-1",
                    segment_id=segment.id,
                    position=index,
                    content=child_node_id,
                    word_count=1,
                    created_by="user-1",
                    index_node_id=child_node_id,
                )
                for index, child_node_id in enumerate(child_node_ids, start=1)
            ]
        )
        self.session.flush()
        return segment

    def _stored_child_nodes(self) -> set[tuple[str, str | None]]:
        return {(child.dataset_id, child.index_node_id) for child in self.session.scalars(select(ChildChunk))}

    def test_transform_paragraph_builds_parent_and_child_docs(self, processor: ParentChildIndexProcessor) -> None:
        # Cleaning rewrites "<|" and "|>"; the blank line becomes a chunk that must be dropped.
        source_document = Document(
            page_content=".parent <|one|>;two\n..\n ", metadata={"dataset_id": "dataset-1", "document_id": "doc-1"}
        )
        on_file_created = Mock()

        with patch.object(
            processor, "_get_content_files", return_value=[AttachmentDocument(page_content="image", metadata={})]
        ) as get_content_files:
            result = processor.transform(
                [source_document],
                process_rule=self._process_rule("paragraph"),
                preview=False,
                tenant_id="tenant-1",
                session=self.session,
                on_upload_file_created=on_file_created,
            )

        assert [document.page_content for document in result] == ["parent <one>;two", "."]
        # A parent stays even if none of its children has text.
        assert result[1].children == []
        assert result[0].attachments == [AttachmentDocument(page_content="image", metadata={})]
        children = result[0].children or []
        assert [child.page_content for child in children] == ["parent <one>", "two"]
        assert len({result[0].metadata["doc_id"], *(child.metadata["doc_id"] for child in children)}) == 3
        # The parent hash covers the cleaned chunk before its leading symbol is removed.
        assert result[0].metadata["doc_hash"] == "d58227787df6573b6d59c39fb3ae7fddb621ee61cf91a41a31545a6518e23b8b"
        assert get_content_files.call_args.kwargs["on_upload_file_created"] is on_file_created

    @pytest.mark.parametrize(("preview", "expected_count"), [(True, 10), (False, 11)])
    def test_transform_preview_returns_after_ten_parent_chunks(
        self, processor: ParentChildIndexProcessor, preview: bool, expected_count: int
    ) -> None:
        documents = [
            Document(page_content="\n".join(f"chunk-{i}" for i in range(10)), metadata={"document_id": "doc-1"}),
            Document(page_content="chunk-10", metadata={"document_id": "doc-2"}),
        ]

        result = processor.transform(
            documents,
            process_rule=self._process_rule("paragraph"),
            preview=preview,
            tenant_id="tenant-1",
            on_upload_file_created=_ignore_created_file,
            session=self.session,
        )

        assert [document.page_content for document in result] == [f"chunk-{i}" for i in range(expected_count)]

    @pytest.mark.parametrize(
        ("preview", "expected_children"),
        [
            (True, ["child-0", "child-1"]),
            (False, ["child-0", "child-1", "\nchild-2", "child-3", "child-4"]),
        ],
    )
    def test_transform_full_doc_mode_trims_children_for_preview(
        self, processor: ParentChildIndexProcessor, preview: bool, expected_children: list[str]
    ) -> None:
        docs = [
            Document(page_content="child-0;child-1;", metadata={"dataset_id": "dataset-1", "document_id": "doc-1"}),
            Document(
                page_content="child-2;child-3;child-4", metadata={"dataset_id": "dataset-1", "document_id": "doc-1"}
            ),
        ]
        on_file_created = _ignore_created_file

        with (
            patch.object(
                processor, "_get_content_files", return_value=[AttachmentDocument(page_content="image", metadata={})]
            ) as get_content_files,
            config_overrides_context(CHILD_CHUNKS_PREVIEW_NUMBER=2),
        ):
            result = processor.transform(
                docs,
                process_rule=self._process_rule("full-doc"),
                preview=preview,
                tenant_id="tenant-1",
                session=self.session,
                on_upload_file_created=on_file_created,
            )

        assert len(result) == 1
        assert result[0].page_content == "child-0;child-1;\nchild-2;child-3;child-4"
        children = result[0].children or []
        assert [child.page_content for child in children] == expected_children
        assert result[0].attachments == [AttachmentDocument(page_content="image", metadata={})]
        assert result[0].metadata["doc_hash"] == "3b21173d8825062b45a62bf01827a5dcb9036fe4f03b159783b751d3c2cdf778"
        assert get_content_files.call_args.kwargs["on_upload_file_created"] is on_file_created

    def test_load_creates_vector_and_keyword_indexes_for_child_docs(
        self, processor: ParentChildIndexProcessor, dataset: Dataset
    ) -> None:
        parent_doc = Document(
            page_content="parent",
            metadata={},
            children=[
                ChildDocument(page_content="child-1", metadata={}),
                ChildDocument(page_content="child-2", metadata={}),
            ],
        )
        multimodal_docs = [AttachmentDocument(page_content="image", metadata={})]
        session = self.session

        with (
            patch("core.rag.index_processor.processor.parent_child_index_processor.Vector") as mock_vector_cls,
            patch("core.rag.index_processor.processor.parent_child_index_processor.Keyword") as mock_keyword_cls,
        ):
            vector = mock_vector_cls.return_value
            processor.load(dataset, [parent_doc], multimodal_documents=multimodal_docs, session=session)

        mock_vector_cls.assert_called_once_with(dataset, session=session)
        assert vector.create.call_count == 1
        formatted_docs = vector.create.call_args[0][0]
        assert len(formatted_docs) == 2
        assert all(isinstance(doc, Document) for doc in formatted_docs)
        vector.create_multimodal.assert_called_once_with(multimodal_docs)
        mock_keyword_cls.return_value.add_texts.assert_called_once_with(formatted_docs, session)

    def test_load_skips_keyword_index_when_disabled(
        self, processor: ParentChildIndexProcessor, dataset: Dataset
    ) -> None:
        parent_doc = Document(
            page_content="parent",
            metadata={},
            children=[ChildDocument(page_content="child", metadata={})],
        )

        with (
            patch("core.rag.index_processor.processor.parent_child_index_processor.Vector") as mock_vector_cls,
            patch("core.rag.index_processor.processor.parent_child_index_processor.Keyword") as mock_keyword_cls,
        ):
            processor.load(dataset, [parent_doc], with_keywords=False, session=self.session)

        mock_vector_cls.return_value.create.assert_called_once()
        mock_keyword_cls.assert_not_called()

    def test_load_skips_empty_child_batches(self, processor: ParentChildIndexProcessor, dataset: Dataset) -> None:
        parent_doc = Document(page_content="parent", metadata={}, children=[])

        with (
            patch("core.rag.index_processor.processor.parent_child_index_processor.Vector") as mock_vector_cls,
            patch("core.rag.index_processor.processor.parent_child_index_processor.Keyword") as mock_keyword_cls,
        ):
            processor.load(dataset, [parent_doc], session=self.session)

        mock_vector_cls.assert_called_once_with(dataset, session=self.session)
        mock_vector_cls.return_value.create.assert_not_called()
        mock_keyword_cls.assert_not_called()

    def test_load_economy_indexes_keywords_without_vectors(
        self, processor: ParentChildIndexProcessor, dataset: Dataset
    ) -> None:
        dataset.indexing_technique = IndexTechniqueType.ECONOMY
        parent_doc = Document(
            page_content="parent",
            metadata={},
            children=[ChildDocument(page_content="child", metadata={})],
        )

        with (
            patch("core.rag.index_processor.processor.parent_child_index_processor.Vector") as mock_vector_cls,
            patch("core.rag.index_processor.processor.parent_child_index_processor.Keyword") as mock_keyword_cls,
        ):
            processor.load(dataset, [parent_doc], session=self.session)

        mock_vector_cls.assert_not_called()
        keyword_documents = mock_keyword_cls.return_value.add_texts.call_args.args[0]
        assert [document.page_content for document in keyword_documents] == ["child"]
        mock_keyword_cls.return_value.add_texts.assert_called_once_with(keyword_documents, self.session)

    # The rows are usually deleted before this cleanup runs, but the vectors must still go.
    @pytest.mark.parametrize("segment_exists", [True, False])
    def test_clean_with_precomputed_child_ids(
        self, processor: ParentChildIndexProcessor, dataset: Dataset, segment_exists: bool
    ) -> None:
        if segment_exists:
            self._add_segment(
                tenant_id="tenant-1",
                dataset_id="dataset-1",
                node_id="node-1",
                child_node_ids=["child-1", "child-2", "child-3"],
            )
        self._add_segment(
            tenant_id="tenant-2", dataset_id="dataset-2", node_id="node-1", child_node_ids=["child-1", "child-2"]
        )

        with (
            patch("core.rag.index_processor.processor.parent_child_index_processor.Vector") as mock_vector_cls,
            patch("core.rag.index_processor.processor.parent_child_index_processor.Keyword") as mock_keyword_cls,
        ):
            vector = mock_vector_cls.return_value
            processor.clean(
                dataset,
                ["node-1"],
                delete_child_chunks=True,
                precomputed_child_node_ids=["child-1", "child-2"],
                session=self.session,
            )

        vector.delete_by_ids.assert_called_once_with(["child-1", "child-2"])
        expected = {("dataset-2", "child-1"), ("dataset-2", "child-2")}
        if segment_exists:
            expected.add(("dataset-1", "child-3"))
        assert self._stored_child_nodes() == expected
        mock_keyword_cls.return_value.delete_by_ids.assert_called_once_with(["child-1", "child-2"], self.session)

    @pytest.mark.parametrize("delete_child_chunks", [False, True])
    def test_clean_queries_child_ids_when_not_precomputed(
        self, processor: ParentChildIndexProcessor, dataset: Dataset, delete_child_chunks: bool
    ) -> None:
        self._add_segment(
            tenant_id="tenant-1", dataset_id="dataset-1", node_id="node-1", child_node_ids=["child-1", "child-2"]
        )

        with (
            patch("core.rag.index_processor.processor.parent_child_index_processor.Vector") as mock_vector_cls,
            patch("core.rag.index_processor.processor.parent_child_index_processor.Keyword") as mock_keyword_cls,
        ):
            vector = mock_vector_cls.return_value
            processor.clean(dataset, ["node-1"], delete_child_chunks=delete_child_chunks, session=self.session)

        vector.delete_by_ids.assert_called_once_with(["child-1", "child-2"])
        assert len(self._stored_child_nodes()) == (0 if delete_child_chunks else 2)
        mock_keyword_cls.return_value.delete_by_ids.assert_called_once_with(["child-1", "child-2"], self.session)

    def test_clean_skips_keyword_cleanup_when_disabled(
        self, processor: ParentChildIndexProcessor, dataset: Dataset
    ) -> None:
        with (
            patch("core.rag.index_processor.processor.parent_child_index_processor.Vector") as mock_vector_cls,
            patch("core.rag.index_processor.processor.parent_child_index_processor.Keyword") as mock_keyword_cls,
        ):
            processor.clean(
                dataset,
                ["node-1"],
                with_keywords=False,
                precomputed_child_node_ids=["child-1"],
                session=self.session,
            )

        mock_vector_cls.return_value.delete_by_ids.assert_called_once_with(["child-1"])
        mock_keyword_cls.assert_not_called()

    def test_clean_economy_removes_keywords_without_vectors(
        self, processor: ParentChildIndexProcessor, dataset: Dataset
    ) -> None:
        dataset.indexing_technique = IndexTechniqueType.ECONOMY

        with (
            patch("core.rag.index_processor.processor.parent_child_index_processor.Vector") as mock_vector_cls,
            patch("core.rag.index_processor.processor.parent_child_index_processor.Keyword") as mock_keyword_cls,
        ):
            processor.clean(
                dataset,
                ["node-1"],
                precomputed_child_node_ids=["child-1"],
                session=self.session,
            )

        mock_vector_cls.assert_not_called()
        mock_keyword_cls.return_value.delete_by_ids.assert_called_once_with(["child-1"], self.session)

    def test_clean_dataset_wide_cleanup(self, processor: ParentChildIndexProcessor, dataset: Dataset) -> None:
        for tenant_id, dataset_id in (("tenant-1", "dataset-1"), ("tenant-1", "dataset-2"), ("tenant-2", "dataset-3")):
            self._add_segment(
                tenant_id=tenant_id, dataset_id=dataset_id, node_id="node-1", child_node_ids=["child-1", "child-2"]
            )

        with (
            patch("core.rag.index_processor.processor.parent_child_index_processor.Vector") as mock_vector_cls,
            patch("core.rag.index_processor.processor.parent_child_index_processor.Keyword") as mock_keyword_cls,
        ):
            vector = mock_vector_cls.return_value
            # The second call finds no child rows and must still delete the vectors.
            for _ in range(2):
                processor.clean(dataset, None, delete_child_chunks=True, session=self.session)

        assert vector.delete.call_count == 2
        assert self._stored_child_nodes() == {
            ("dataset-2", "child-1"),
            ("dataset-2", "child-2"),
            ("dataset-3", "child-1"),
            ("dataset-3", "child-2"),
        }
        assert mock_keyword_cls.return_value.delete.call_count == 2
        mock_keyword_cls.return_value.delete.assert_called_with(session=self.session)

    def test_split_child_nodes_requires_subchunk_segmentation(self, processor: ParentChildIndexProcessor) -> None:
        rules = Rule(subchunk_segmentation=None)

        with pytest.raises(ValueError, match="No subchunk segmentation found"):
            processor.split_child_nodes(Document(page_content="parent", metadata={}), rules, "custom", None)

    def test_split_child_nodes_generates_child_documents(self, processor: ParentChildIndexProcessor) -> None:
        rules = Rule(subchunk_segmentation=Segmentation(max_tokens=200, chunk_overlap=10, separator="\n"))

        child_docs = processor.split_child_nodes(
            Document(page_content=".child-1\n ", metadata={}), rules, "custom", None
        )

        assert len(child_docs) == 1
        assert child_docs[0].page_content == "child-1"
        assert child_docs[0].metadata["doc_hash"] == "442c112cf76c81fb2a6b3c09ba28430e09ec44eea7d11079e4b114ab48047bd0"

    def test_index_creates_process_rule_segments_and_vectors(
        self, processor: ParentChildIndexProcessor, dataset: Dataset, dataset_document: DatasetDocument
    ) -> None:
        image = File(
            file_id="file-1",
            filename="image.png",
            file_type=FileType.IMAGE,
            transfer_method=FileTransferMethod.LOCAL_FILE,
            reference="file-1",
        )
        chunks = {
            "parent_mode": "full-doc",
            "parent_child_chunks": [
                {"parent_content": "parent text", "child_contents": ["child-1", "child-2"], "files": [image]}
            ],
        }
        session = self.session
        phase_events: list[str] = []
        event.listen(session, "after_commit", lambda _session: phase_events.append("commit"))

        with (
            patch(
                "core.rag.index_processor.processor.parent_child_index_processor.DatasetDocumentStore"
            ) as mock_store_cls,
            patch(
                "core.rag.index_processor.processor.parent_child_index_processor.calculate_segment_token_counts"
            ) as mock_token_counter,
            patch("core.rag.index_processor.processor.parent_child_index_processor.Vector") as mock_vector_cls,
            patch("core.rag.index_processor.processor.parent_child_index_processor.Keyword") as mock_keyword_cls,
        ):
            mock_token_counter.side_effect = lambda **_kwargs: phase_events.append("count") or [11]
            mock_store_cls.return_value.add_documents.side_effect = lambda **_kwargs: phase_events.append("store")
            mock_vector_cls.return_value.create.side_effect = lambda _documents: phase_events.append("vector")
            processor.index(dataset, dataset_document, chunks, session)

        assert phase_events == ["count", "store", "commit", "vector"]
        dataset_rule = session.get(DatasetProcessRule, dataset_document.dataset_process_rule_id)
        assert dataset_rule is not None
        assert dataset_rule.dataset_id == "dataset-1"
        assert dataset_rule.mode == ProcessRuleMode.HIERARCHICAL
        assert dataset_rule.rules_dict == {"parent_mode": "full-doc"}
        documents = mock_token_counter.call_args.kwargs["documents"]
        assert [document.page_content for document in documents] == ["parent text"]
        assert [child.page_content for child in documents[0].children] == ["child-1", "child-2"]
        assert documents[0].attachments == [
            AttachmentDocument(
                page_content="image.png",
                metadata={
                    "doc_id": "file-1",
                    "doc_hash": "",
                    "document_id": "doc-1",
                    "dataset_id": "dataset-1",
                    "doc_type": DocType.IMAGE,
                },
            )
        ]
        mock_token_counter.assert_called_once_with(dataset=dataset, documents=documents)
        mock_store_cls.return_value.add_documents.assert_called_once_with(
            session=session,
            docs=documents,
            token_counts=[11],
            save_child=True,
        )
        mock_vector_cls.assert_called_once_with(dataset, session=session)
        indexed_child_documents = mock_vector_cls.return_value.create.call_args.args[0]
        assert [document.page_content for document in indexed_child_documents] == ["child-1", "child-2"]
        assert all(type(document) is Document for document in indexed_child_documents)
        mock_vector_cls.return_value.create.assert_called_once_with(indexed_child_documents)
        mock_vector_cls.return_value.create_multimodal.assert_called_once()
        mock_keyword_cls.return_value.add_texts.assert_called_once_with(indexed_child_documents, session)

    def test_index_uses_content_files_when_files_missing(
        self, processor: ParentChildIndexProcessor, dataset: Dataset, dataset_document: DatasetDocument
    ) -> None:
        chunks = {"parent_child_chunks": [{"parent_content": "parent", "child_contents": ["child"]}]}
        session = self.session
        loaded_account = Account(name="User", email="user@example.com")
        load_user = Mock(return_value=loaded_account)

        with (
            patch("core.rag.index_processor.processor.parent_child_index_processor.load_account", new=load_user),
            patch.object(
                processor, "_get_content_files", return_value=[AttachmentDocument(page_content="image", metadata={})]
            ) as mock_files,
            patch("core.rag.index_processor.processor.parent_child_index_processor.DatasetDocumentStore"),
            patch(
                "core.rag.index_processor.processor.parent_child_index_processor.calculate_segment_token_counts",
                return_value=[11],
            ),
            patch("core.rag.index_processor.processor.parent_child_index_processor.Vector"),
            patch("core.rag.index_processor.processor.parent_child_index_processor.Keyword"),
        ):
            processor.index(dataset, dataset_document, chunks, session)

        mock_files.assert_called_once()
        load_user.assert_called_once_with(dataset_document.created_by)
        assert mock_files.call_args.kwargs["current_user"] is loaded_account
        assert mock_files.call_args.kwargs["session"] is session

    def test_index_skips_child_indexes_when_parent_has_no_children(
        self, processor: ParentChildIndexProcessor, dataset: Dataset, dataset_document: DatasetDocument
    ) -> None:
        chunks = ParentChildStructureChunk(
            parent_mode=ParentMode.PARAGRAPH,
            parent_child_chunks=[ParentChildChunk(parent_content="parent", child_contents=[], files=[])],
        ).model_dump()
        session = self.session

        with (
            patch(
                "core.rag.index_processor.processor.parent_child_index_processor.load_account",
                return_value=Account(name="Creator", email="creator@example.com"),
            ),
            patch.object(
                processor, "_get_content_files", return_value=[AttachmentDocument(page_content="image", metadata={})]
            ),
            patch(
                "core.rag.index_processor.processor.parent_child_index_processor.helper.generate_text_hash",
                return_value="hash",
            ),
            patch("core.rag.index_processor.processor.parent_child_index_processor.DatasetDocumentStore"),
            patch(
                "core.rag.index_processor.processor.parent_child_index_processor.calculate_segment_token_counts",
                return_value=[11],
            ),
            patch("core.rag.index_processor.processor.parent_child_index_processor.Vector") as mock_vector_cls,
            patch("core.rag.index_processor.processor.parent_child_index_processor.Keyword") as mock_keyword_cls,
        ):
            processor.index(dataset, dataset_document, chunks, session)

        mock_vector_cls.assert_called_once_with(dataset, session=session)
        mock_vector_cls.return_value.create.assert_not_called()
        mock_vector_cls.return_value.create_multimodal.assert_called_once()
        mock_keyword_cls.assert_not_called()

    def test_index_raises_when_account_missing(
        self, processor: ParentChildIndexProcessor, dataset: Dataset, dataset_document: DatasetDocument
    ) -> None:
        chunks = {"parent_child_chunks": [{"parent_content": "parent", "child_contents": ["child"]}]}

        with patch("core.rag.index_processor.processor.parent_child_index_processor.load_account", return_value=None):
            with pytest.raises(ValueError, match="Invalid account"):
                processor.index(dataset, dataset_document, chunks, self.session)

    def test_format_preview_returns_parent_child_structure(self, processor: ParentChildIndexProcessor) -> None:
        preview = processor.format_preview(
            {"parent_child_chunks": [{"parent_content": "parent", "child_contents": ["child-1", "child-2"]}]}
        )

        assert preview == {
            "chunk_structure": "hierarchical_model",
            "parent_mode": "paragraph",
            "preview": [{"content": "parent", "child_chunks": ["child-1", "child-2"]}],
            "total_segments": 1,
        }
