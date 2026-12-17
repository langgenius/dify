"""What the knowledge MCP endpoint asks of the OAuth authorization server: its path, scope and token prefixes."""

from constants.oauth_bearer import Scope

# Stored in ``oauth_grants.resource``: the resource path, not its URL.
RESOURCE_PATH = "/mcp/knowledge"
KNOWLEDGE_AGENT_SCOPES: tuple[str, ...] = (Scope.KNOWLEDGE_READ.value,)
DEFAULT_KNOWLEDGE_AGENT_SCOPE = Scope.KNOWLEDGE_READ.value

PERSONAL_TOKEN_DEFAULT_DAYS = 30
PERSONAL_TOKEN_MAX_DAYS = 365
MAX_GRANT_KNOWLEDGE_BASES = 100

ACCESS_TOKEN_PREFIX = "dfok_"
REFRESH_TOKEN_PREFIX = "dfokr_"
DCR_CLIENT_ID_PREFIX = "dfokc_"
# The `client_id` column of `oauth_access_tokens` for knowledge-agent rows; the connection itself
# (and its OAuth client, if any) is linked through `grant_id`.
TOKEN_ROW_CLIENT_ID = "knowledge-agent"
