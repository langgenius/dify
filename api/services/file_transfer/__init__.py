"""Cleanup of the files older versions parked on the server for MCP agents.

Nothing parks a file any more: an agent sends its files with a one-shot command (``services.one_shot_call``). What is
left expires within the hour. ``purge_expired`` deletes it, ``sweep_orphans`` deletes stored bytes left without a row.
"""

from services.file_transfer.contracts import PurgeResult, Transfer, TransferRepository
from services.file_transfer.service import FileTransferService

__all__ = ["FileTransferService", "PurgeResult", "Transfer", "TransferRepository"]
