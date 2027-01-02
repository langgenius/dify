from pydantic import Field, NonNegativeFloat, NonNegativeInt, PositiveFloat, PositiveInt, model_validator
from pydantic_settings import BaseSettings


class AgentBackendConfig(BaseSettings):
    """
    Configuration settings for the Agent backend runtime integration.
    """

    AGENT_SANDBOX_METERING_ENABLED: bool = Field(default=False, description="Persist independent E2B runtime usage.")
    AGENT_SANDBOX_METERING_PROJECT_ID: str = Field(
        default="", description="Allowed E2B project/team for this database."
    )
    AGENT_SANDBOX_METERING_START_AT: str = Field(
        default="", description="Immutable UTC activation instant, aligned to a whole second; required when enabled."
    )
    AGENT_SANDBOX_METERING_INTERVAL_SECONDS: int | str = Field(
        default=60,
        description="Celery Beat interval in seconds; validated only when registering optional usage collection.",
    )

    AGENT_CALL_CONCURRENT_LIMIT: PositiveInt = Field(
        default=4, description="Maximum primary Agent Call slots in one self-hosted workspace."
    )
    AGENT_CALL_SAAS_CONCURRENT_LIMITS: dict[str, PositiveInt] = Field(
        default_factory=lambda: {"sandbox": 2, "professional": 4, "team": 8},
        description="Agent Call workspace slots per Cloud subscription plan.",
    )
    AGENT_CALL_EXECUTION_TIMEOUT_SECONDS: PositiveInt = Field(
        default=900, description="Maximum Agent Call time including its wait for a worker slot."
    )
    AGENT_CALL_DISPATCH_LEASE_SECONDS: PositiveInt = Field(
        default=120, description="How long an unbound Agent Call submit remains recoverable as in progress."
    )
    AGENT_CALL_RECOVERY_INTERVAL_SECONDS: PositiveInt = Field(
        default=5, description="How often the workers recover missed dispatch and observation wakeups."
    )

    AGENT_BACKEND_BASE_URL: str | None = Field(
        description="Base URL for the Dify Agent backend service.",
        default=None,
    )

    AGENT_BACKEND_API_TOKEN: str | None = Field(
        description="Bearer token for authenticating with the Agent backend control-plane API.",
        default=None,
    )

    AGENT_BACKEND_USE_FAKE: bool = Field(
        description="Use the deterministic in-process fake Agent backend client.",
        default=False,
    )

    AGENT_BACKEND_FAKE_SCENARIO: str = Field(
        description="Scenario used by the fake Agent backend client.",
        default="success",
    )

    AGENT_BACKEND_STREAM_READ_TIMEOUT_SECONDS: PositiveFloat = Field(
        description="Read timeout for one Agent backend SSE connection.",
        default=30,
    )

    AGENT_BACKEND_STREAM_MAX_RECONNECTS: NonNegativeInt = Field(
        description="Maximum Agent backend SSE reconnects before failing the run.",
        default=3,
    )

    AGENT_BACKEND_HOME_SNAPSHOT_TIMEOUT_SECONDS: PositiveFloat = Field(
        description=(
            "Client timeout for Agent backend calls that may carry a Home Snapshot transfer: "
            "snapshot capture and delete, and Execution Binding creation that restores one. "
        ),
        default=45.0,
    )

    AGENT_BACKEND_BINDING_FILE_DOWNLOAD_TIMEOUT_SECONDS: PositiveFloat = Field(
        description="Client timeout for converting a Binding file to a ToolFile through the Agent backend.",
        default=240,
    )

    AGENT_SHELL_ENABLED: bool = Field(
        description=(
            "Inject the Home, Workspace, Sandbox, and Shell runtime layers into Agent runs. "
            "Requires Dify Agent to have a deployment-selected runtime backend."
        ),
        default=True,
    )

    AGENT_APP_TEXT_DELTA_DEBOUNCE_SECONDS: NonNegativeFloat = Field(
        description=(
            "Buffer Agent App assistant text deltas for up to this many seconds before "
            "publishing SSE chunks. Set to 0 to publish each delta immediately."
        ),
        default=0.5,
    )

    AGENT_KNOWLEDGE_MAX_RESULT_CONTENT_CHARS: PositiveInt = Field(
        description="Maximum characters of each knowledge retrieval result exposed to the Agent model.",
        default=2000,
    )

    AGENT_KNOWLEDGE_MAX_OBSERVATION_CHARS: PositiveInt = Field(
        description="Maximum characters of the entire knowledge retrieval observation, including metadata.",
        default=12000,
    )

    @model_validator(mode="after")
    def validate_knowledge_observation_limits(self) -> "AgentBackendConfig":
        if self.AGENT_KNOWLEDGE_MAX_OBSERVATION_CHARS < self.AGENT_KNOWLEDGE_MAX_RESULT_CONTENT_CHARS:
            raise ValueError(
                "AGENT_KNOWLEDGE_MAX_OBSERVATION_CHARS must be greater than or equal to "
                "AGENT_KNOWLEDGE_MAX_RESULT_CONTENT_CHARS"
            )
        return self
