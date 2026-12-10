"""An OAuth 2.1 authorization server for the platform's protected resources.

It owns clients, consent codes, grants and tokens. It imports no resource: each one is registered
in a ``ResourceRegistry`` by the caller (``services.mcp_authorization``).
"""
