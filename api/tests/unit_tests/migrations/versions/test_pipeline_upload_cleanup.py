import json
from io import StringIO
from pathlib import Path
from runpy import run_path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations


@pytest.mark.parametrize("offline", [False, True])
def test_upgrade_preserves_only_cleanup_ids_added_after_the_recorded_source(offline: bool) -> None:
    revision = run_path(
        str(
            Path(__file__).resolve().parents[4]
            / "migrations/versions/2026_12_02_0100-1f83bcd9774a_isolate_pipeline_upload_cleanup.py"
        )
    )
    with sa.create_engine("sqlite://").begin() as conn:
        conn.exec_driver_sql(
            "CREATE TABLE documents (id TEXT PRIMARY KEY, created_from TEXT, "
            "pipeline_execution_log_id TEXT, data_source_type TEXT, data_source_info TEXT)"
        )
        conn.exec_driver_sql(
            "CREATE TABLE document_pipeline_execution_logs (id TEXT, document_id TEXT, "
            "datasource_type TEXT, datasource_info TEXT)"
        )
        for doc_id in ("matched", "missing", "ambiguous"):
            conn.exec_driver_sql(
                "INSERT INTO documents VALUES (?, 'rag-pipeline', NULL, 'website_crawl', ?)",
                (doc_id, json.dumps({"url": "page", "_pending_upload_cleanup_ids": ["incoming", "unbound"]})),
            )
        for doc_id in ("matched", "ambiguous", "ambiguous"):
            conn.exec_driver_sql(
                "INSERT INTO document_pipeline_execution_logs VALUES ('entry', ?, 'website_crawl', ?)",
                (doc_id, json.dumps({"url": "page", "_pending_upload_cleanup_ids": ["incoming"]})),
            )
        conn.exec_driver_sql("UPDATE documents SET created_from = 'web' WHERE id = 'ambiguous'")
        conn.exec_driver_sql(
            "INSERT INTO document_pipeline_execution_logs VALUES ('older', 'ambiguous', 'website_crawl', ?)",
            (json.dumps({"url": "old", "_pending_upload_cleanup_ids": ["unbound"]}),),
        )
        sql = StringIO()
        context = MigrationContext.configure(conn, opts={"as_sql": offline, "output_buffer": sql})
        with Operations.context(context):
            revision["upgrade"]()
        if offline:
            for statement in sql.getvalue().split(";"):
                if statement.strip():
                    conn.exec_driver_sql(statement)
        # Simulate a database already stamped by the original offline migration.
        conn.exec_driver_sql("UPDATE documents SET pipeline_upload_cleanup_ids = NULL WHERE id = 'ambiguous'")
        fix = run_path(str(next(Path(__file__).resolve().parents[4].glob("migrations/versions/*185a932bd468*"))))
        sql = StringIO()
        with Operations.context(MigrationContext.configure(conn, opts={"as_sql": offline, "output_buffer": sql})):
            fix["upgrade"]()
        if offline:
            conn.exec_driver_sql(sql.getvalue().strip())
        rows = dict(conn.exec_driver_sql("SELECT id, pipeline_upload_cleanup_ids FROM documents").tuples().all())
        if offline:
            assert rows["matched"] is None
        else:
            assert json.loads(rows["matched"]) == {"segments": ["unbound"]}
        assert rows["missing"] is None
        assert json.loads(rows["ambiguous"]) == {}
        with Operations.context(MigrationContext.configure(conn)):
            revision["downgrade"]()
        assert "pipeline_upload_cleanup_ids" not in [
            column["name"] for column in sa.inspect(conn).get_columns("documents")
        ]
