"""Addresses of this blueprint's routes, as a client outside the server reaches them."""

from flask import request

from extensions.ext_application_services import application_services


def public_url(path: str) -> str:
    """Precondition: inside a request. Postcondition: the public address of ``path``, on the host MCP clients sign in
    to: behind a proxy that ends HTTPS, the request itself looks like plain HTTP."""
    urls = application_services().authorization_server.urls.for_request(request.host_url)
    return urls.resource_url(path)
