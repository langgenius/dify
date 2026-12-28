"""Request and response models of the Service API conversation endpoints."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from controllers.console.explore.conversation import ConversationRenamePayload as ConsolePayload
from controllers.service_api.app.conversation import (
    ConversationListQuery,
    ConversationRenamePayload,
    ConversationVariableResponse,
    ConversationVariablesQuery,
)
from controllers.service_api.app.conversation import ConversationRenamePayload as ServicePayload
from graphon.variables.types import SegmentType


class TestConversationCases:
    class TestConversationListQuery:
        """Test suite for ConversationListQuery Pydantic model."""

        def test_query_with_defaults(self) -> None:
            """Test query with default values."""
            query = ConversationListQuery()
            assert query.last_id is None
            assert query.limit == 20
            assert query.sort_by == "-updated_at"

    class TestConversationRenamePayload:
        """Test suite for ConversationRenamePayload Pydantic model."""

        def test_payload_requires_name_when_auto_generate_false(self) -> None:
            """Test that name is required when auto_generate is False."""
            with pytest.raises(
                ValueError,
                match=(
                    "1 validation error for ConversationRenamePayload\\\n  Value error, "
                    "name is required when auto_generate is false"
                ),
            ) as exc_info:
                ConversationRenamePayload(auto_generate=False)
            assert "name is required when auto_generate is false" in str(exc_info.value)

    class TestConversationVariablesQuery:
        """Test suite for ConversationVariablesQuery Pydantic model."""

        def test_query_with_defaults(self) -> None:
            """Test query with default values."""
            query = ConversationVariablesQuery()
            assert query.last_id is None
            assert query.limit == 20
            assert query.variable_name is None

        def test_query_allows_hyphen_in_variable_name(self) -> None:
            """Test that hyphens are allowed in variable names."""
            query = ConversationVariablesQuery(variable_name="my-variable")
            assert query.variable_name == "my-variable"

        def test_query_allows_underscore_in_variable_name(self) -> None:
            """Test that underscores are allowed in variable names."""
            query = ConversationVariablesQuery(variable_name="my_variable")
            assert query.variable_name == "my_variable"

        def test_query_allows_period_in_variable_name(self) -> None:
            """Test that periods are allowed in variable names."""
            query = ConversationVariablesQuery(variable_name="config.setting")
            assert query.variable_name == "config.setting"

        def test_query_rejects_sql_injection_single_quote(self) -> None:
            """Test that single quotes are rejected (SQL injection prevention)."""
            with pytest.raises(
                ValueError, match="1 validation error for ConversationVariablesQuery\\\nvariable_name"
            ) as exc_info:
                ConversationVariablesQuery(variable_name="'; DROP TABLE users;--")
            assert "can only contain" in str(exc_info.value)

        def test_query_rejects_sql_injection_comment(self) -> None:
            """Test that SQL comments are rejected."""
            with pytest.raises(
                ValueError, match="1 validation error for ConversationVariablesQuery\\\nvariable_name"
            ) as exc_info:
                ConversationVariablesQuery(variable_name="name--comment")
            assert "invalid characters" in str(exc_info.value)

    class TestConversationVariableResponseModels:
        def test_variable_response_normalizes_value_type_and_timestamps(self) -> None:
            """Given an integer segment type and UTC timestamps, expose a number and epoch seconds."""
            created_at = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
            response = ConversationVariableResponse.model_validate(
                {
                    "id": "550e8400-e29b-41d4-a716-446655440000",
                    "name": "foo",
                    "value_type": SegmentType.INTEGER,
                    "value": 1,
                    "description": "desc",
                    "created_at": created_at,
                    "updated_at": created_at,
                }
            )
            assert response.value_type == "number"
            assert response.value == "1"
            assert response.created_at == int(created_at.timestamp())
            assert response.updated_at == int(created_at.timestamp())

        def test_variable_response_normalizes_string_value_type_alias(self) -> None:
            """Given the integer type alias, expose the canonical number type."""
            response = ConversationVariableResponse.model_validate(
                {
                    "id": "550e8400-e29b-41d4-a716-446655440000",
                    "name": "foo",
                    "value_type": SegmentType.INTEGER.value,
                }
            )

            assert response.value_type == "number"


class TestConversationRenamePayloadCases:
    from tests.unit_tests.conftest import app

    app = staticmethod(app)

    @staticmethod
    @pytest.mark.parametrize("payload_cls", [ConsolePayload, ServicePayload])
    def test_payload_allows_auto_generate_without_name(payload_cls: type[ConversationRenamePayload]) -> None:
        """Given either endpoint payload model, accept automatic naming without a name."""
        payload = payload_cls.model_validate({"auto_generate": True})

        assert payload.auto_generate is True
        assert payload.name is None

    @staticmethod
    @pytest.mark.parametrize("payload_cls", [ConsolePayload, ServicePayload])
    @pytest.mark.parametrize("value", [None, "", "   "])
    def test_payload_requires_name_when_not_auto_generate(
        payload_cls: type[ConversationRenamePayload], value: str | None
    ) -> None:
        """Given either endpoint model and a blank name, reject manual naming with ValidationError."""
        with pytest.raises(ValidationError):
            payload_cls.model_validate({"name": value, "auto_generate": False})
