"""Click presentation for the knowledge-only path of vdb-migrate."""

import click

from services.knowledge.indexing.vector_migration import Progress


def _report(message: str, status: Progress) -> None:
    """Render migration progress using the existing CLI colors."""
    colors = {Progress.SUCCESS: "green", Progress.ERROR: "red"}
    click.echo(click.style(message, fg=colors[status]) if status in colors else message)


def migrate_knowledge_vector_database() -> None:
    """Rebuild knowledge indexes after app setup. Page errors and interrupts propagate."""
    from extensions.application_services.knowledge import build_vector_migration

    build_vector_migration().run(_report)
