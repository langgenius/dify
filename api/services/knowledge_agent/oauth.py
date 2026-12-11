"""Limits of the knowledge MCP endpoint's connections."""

PERSONAL_TOKEN_DEFAULT_DAYS = 30
PERSONAL_TOKEN_MAX_DAYS = 365
MAX_GRANT_KNOWLEDGE_BASES = 100
GRANT_NAME_MAX_LENGTH = 100

# The `client_id` column of `oauth_access_tokens` for knowledge-agent rows; the connection itself
# (and its OAuth client, if any) is linked through `grant_id`.
TOKEN_ROW_CLIENT_ID = "knowledge-agent"
