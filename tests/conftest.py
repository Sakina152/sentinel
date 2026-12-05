import asyncio
import sys
from pathlib import Path

import pytest

from sentinel.kb import load_institution, load_regulations

DATA = Path(__file__).resolve().parents[1] / "data"


@pytest.fixture(scope="session")
def event_loop_policy():
    # psycopg's async driver needs the selector event loop on Windows.
    if sys.platform == "win32":
        return asyncio.WindowsSelectorEventLoopPolicy()
    return asyncio.DefaultEventLoopPolicy()


@pytest.fixture(scope="session")
def lumora():
    return load_institution(DATA / "institutions" / "lumora_bank")


@pytest.fixture(scope="session")
def regulations():
    return load_regulations(DATA / "regulations")
