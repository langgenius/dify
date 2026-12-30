"""Validate that default Docker sandbox requirement mounts resolve on fresh checkouts."""

import unittest
from pathlib import Path

DOCKER_DIR = Path(__file__).resolve().parents[1]
SANDBOX_REQUIREMENTS = (
    DOCKER_DIR / "volumes" / "sandbox" / "dependencies" / "python-requirements.txt"
)
COMPOSE_FILES = (
    "docker-compose.yaml",
    "docker-compose-template.yaml",
    "docker-compose.middleware.yaml",
)


class SandboxDependenciesDefaultsTests(unittest.TestCase):
    def test_sandbox_default_requirements_file_is_committed(self):
        self.assertTrue(
            SANDBOX_REQUIREMENTS.is_file(),
            f"{SANDBOX_REQUIREMENTS} must exist in a fresh checkout",
        )

    def test_sandbox_compose_mounts_the_default_requirements_file(self):
        mount = "      - ./volumes/sandbox/dependencies:/dependencies"
        for compose_file in COMPOSE_FILES:
            with self.subTest(compose_file=compose_file):
                content = (DOCKER_DIR / compose_file).read_text(encoding="utf-8")
                self.assertIn(mount, content)
        self.assertTrue(SANDBOX_REQUIREMENTS.is_file())
