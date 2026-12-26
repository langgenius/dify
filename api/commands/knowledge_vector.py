"""Click presentation for the knowledge-only path of vdb-migrate."""

import click

from services.knowledge.indexing.vector_migration import Progress, VectorMigration


def _report(message: str, status: Progress) -> None:
    """Render migration progress using the existing CLI colors."""
    colors = {Progress.SUCCESS: "green", Progress.ERROR: "red"}
    click.echo(click.style(message, fg=colors[status]) if status in colors else message)


def migrate_knowledge_vector_database(*, migration: VectorMigration | None = None) -> None:
    """Run the supplied service or assemble it after app setup. Page errors and interrupts propagate."""
    if migration is None:
        from extensions.application_services.knowledge import build_vector_migration

        migration = build_vector_migration()
    migration.run(_report)
