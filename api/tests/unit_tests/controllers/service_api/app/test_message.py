"""Request model validation for Service API message endpoints."""

import uuid

import pytest

from controllers.service_api.app.message import FeedbackListQuery, MessageListQuery


class TestMessageListQuery:
    """Test suite for MessageListQuery Pydantic model."""

    def test_query_with_defaults(self) -> None:
        """Test query with default values."""
        conversation_id = str(uuid.uuid4())
        query = MessageListQuery(conversation_id=conversation_id)
        assert query.first_id is None
        assert query.limit == 20

    def test_query_rejects_limit_below_minimum(self) -> None:
        """Test query rejects limit < 1."""
        conversation_id = str(uuid.uuid4())
        with pytest.raises(ValueError, match="1 validation error for MessageListQuery\\\nlimit"):
            MessageListQuery(conversation_id=conversation_id, limit=0)  # pyrefly: ignore[bad-argument-type]

    def test_query_rejects_limit_above_maximum(self) -> None:
        """Test query rejects limit > 100."""
        conversation_id = str(uuid.uuid4())
        with pytest.raises(ValueError, match="1 validation error for MessageListQuery\\\nlimit"):
            MessageListQuery(conversation_id=conversation_id, limit=101)  # pyrefly: ignore[bad-argument-type]


class TestFeedbackListQuery:
    """Test suite for FeedbackListQuery Pydantic model."""

    def test_query_with_defaults(self) -> None:
        """Test query with default values."""
        query = FeedbackListQuery()
        assert query.page == 1
        assert query.limit == 20

    def test_query_rejects_page_below_minimum(self) -> None:
        """Test query rejects page < 1."""
        with pytest.raises(ValueError, match="1 validation error for FeedbackListQuery\\\npage"):
            FeedbackListQuery(page=0)  # pyrefly: ignore[bad-argument-type]

    def test_query_limit_boundaries(self) -> None:
        """Test query limit boundaries."""
        query_min = FeedbackListQuery(limit=1)
        assert query_min.limit == 1

        query_max = FeedbackListQuery(limit=101)
        assert query_max.limit == 101  # Max is 101

    def test_query_rejects_limit_below_minimum(self) -> None:
        """Test query rejects limit < 1."""
        with pytest.raises(ValueError, match="1 validation error for FeedbackListQuery\\\nlimit"):
            FeedbackListQuery(limit=0)  # pyrefly: ignore[bad-argument-type]

    def test_query_rejects_limit_above_maximum(self) -> None:
        """Test query rejects limit > 101."""
        with pytest.raises(ValueError, match="1 validation error for FeedbackListQuery\\\nlimit"):
            FeedbackListQuery(limit=102)  # pyrefly: ignore[bad-argument-type]
