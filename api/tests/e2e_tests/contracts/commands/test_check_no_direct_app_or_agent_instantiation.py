"""Exercise the direct App/Agent instantiation guard across syntax forms and false positives."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[5]
SCRIPT = REPO_ROOT / "scripts" / "check_no_direct_app_or_agent_instantiation.py"


def scan(tmp_path: Path, source: str) -> subprocess.CompletedProcess[str]:
    path = tmp_path / "sample.py"
    path.write_text(source, encoding="utf-8")
    return subprocess.run([sys.executable, str(SCRIPT), str(path)], text=True, capture_output=True, check=False)


@pytest.mark.parametrize(
    "source",
    [
        "from models.model import App\nvalue = App()\n",
        "from models import App\nvalue = App(name='demo')\n",
        "from models.agent import Agent\nvalue = Agent(name='demo')\n",
        "from models import Agent as AgentModel\nvalue = AgentModel(name='demo')\n",
        "import models.model as m\nvalue = m.App()\n",
        "import models.agent\nvalue = models.agent.Agent()\n",
        "from models.model import App\nfactory = App\nvalue = factory()\n",
        "from models.model import App\nvalue = App.__new__(App)\n",
        "from models.agent import Agent\nvalue = object.__new__(Agent)\n",
        "from sqlalchemy import insert\nfrom models.model import App\nstmt = insert(App)\n",
        "from sqlalchemy.dialects.postgresql import insert as pg_insert\n"
        "from models.agent import Agent\nstmt = pg_insert(table=Agent)\n",
        "from models.model import App\nstmt = App.__table__.insert()\n",
        "from models.agent import Agent\nsession.bulk_insert_mappings(Agent, [])\n",
    ],
)
def test_rejects_direct_app_and_agent_creation(tmp_path: Path, source: str) -> None:
    result = scan(tmp_path, source)
    assert result.returncode == 1
    assert "no-direct-app-or-agent-instantiation" in result.stdout + result.stderr


@pytest.mark.parametrize(
    "source",
    [
        "from sqlalchemy import select\nfrom models.model import App\nstmt = select(App)\n",
        "from models.agent import Agent\ndef load(session, agent_id):\n    return session.get(Agent, agent_id)\n",
        "class App:\n    pass\nvalue = App()\n",
        "from models.model import App\ndef helper(App):\n    return App()\n",
        "from external_sdk import Agent\nvalue = Agent()\n",
        "from repositories.app_quota_repository import create_app_record, create_roster_agent_record\n"
        "def build(session, quota):\n"
        "    create_app_record(\n"
        "        session, tenant_id='t', name='n', mode=None, enable_site=True, enable_api=True, quota=quota\n"
        "    )\n"
        "    create_roster_agent_record(session, tenant_id='t', name='n', source=None, quota=quota)\n",
    ],
)
def test_allows_queries_unrelated_classes_and_repository_primitives(tmp_path: Path, source: str) -> None:
    result = scan(tmp_path, source)
    assert result.returncode == 0, result.stdout + result.stderr


def test_real_api_tree_passes_guard() -> None:
    result = subprocess.run([sys.executable, str(SCRIPT)], text=True, capture_output=True, check=False)
    assert result.returncode == 0, result.stdout + result.stderr


def test_missing_scan_path_fails(tmp_path: Path) -> None:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(tmp_path / "missing")], text=True, capture_output=True, check=False
    )
    assert result.returncode != 0
