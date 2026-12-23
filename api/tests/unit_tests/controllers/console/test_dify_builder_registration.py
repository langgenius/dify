"""Registration test for the console Dify Builder routes.

Proves that importing ``controllers.console`` (the package ``__init__``)
registers the ``dify_builder`` module and its session Flask-RESTX resources
on ``console_ns`` -- i.e. that the module is wired into the explicit
``from . import (...)`` block alongside its siblings (``feature``,
``human_input_form``, ``workflow_run_archive``), not just importable on its
own.
"""

from controllers.console import console_ns


def test_dify_builder_paths_registered_on_console_ns() -> None:
    # console_ns.resources holds flask_restx.namespace.ResourceRoute namedtuples:
    # ResourceRoute(resource=<Resource class>, urls=(str, ...), route_doc={}, kwargs={}).
    # Verified by inspection: `console_ns.resources[0]` ->
    # ResourceRoute(resource=<class '...AppImportApi'>, urls=('/apps/imports',), ...).
    # We flatten every route's `urls` tuple and check the session paths are
    # present as exact registered URLs (not a substring/joined-string check,
    # which could false-positive on an unrelated route).
    registered_urls = {url for route in console_ns.resources for url in route.urls}

    expected = {
        "/dify-builder/sessions",
        "/dify-builder/sessions/<string:session_id>",
        "/dify-builder/sessions/<string:session_id>/conversation",
        "/dify-builder/sessions/<string:session_id>/stream",
        "/dify-builder/sessions/<string:session_id>/actions",
        "/dify-builder/sessions/<string:session_id>/messages",
        "/dify-builder/sessions/<string:session_id>/stop",
        "/dify-builder/sessions/<string:session_id>/resume",
    }
    missing = expected - registered_urls
    assert not missing, f"dify_builder routes missing from console_ns.resources: {missing}"
