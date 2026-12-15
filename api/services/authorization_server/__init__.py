"""An OAuth 2.1 authorization server for the platform's protected resources.

It owns clients, consent codes, grants and tokens. It imports no resource: whatever depends on one
(``services.knowledge_agent`` for ``/mcp/knowledge``) is passed in.
"""
