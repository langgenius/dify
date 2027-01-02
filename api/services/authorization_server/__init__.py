"""An OAuth 2.1 authorization server for the platform's protected resources.

It owns clients, consent codes, grants and tokens. It imports no resource: each one is registered
in a ``ResourceRegistry`` by the composition root (``extensions.application_services.authorization_server``).
"""
