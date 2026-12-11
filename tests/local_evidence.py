"""Captures and analysis exports that stay on the machine that produced them; a test needing one skips without it."""
import pytest

from dotabyss_ps.release_manifest import project_root


def local_evidence(relative):
    path = project_root() / relative
    if not path.exists():
        pytest.skip(f"{relative} is not part of this test checkout")
    return path
