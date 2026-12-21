"""Scheduled entry point for unused dataset cleanup."""

import time
from datetime import datetime

import click
from celery import shared_task


@shared_task(queue="dataset")
def clean_unused_datasets_task() -> None:
    """Run both cleanup windows at the worker's local time. Discovery failures propagate."""
    from extensions.application_services.knowledge import build_unused_dataset_cleanup_service

    click.echo(click.style("Start clean unused datasets indexes.", fg="green"))
    start_at = time.perf_counter()
    build_unused_dataset_cleanup_service().run(datetime.now())
    end_at = time.perf_counter()
    click.echo(click.style(f"Cleaned unused dataset from db success latency: {end_at - start_at}", fg="green"))
