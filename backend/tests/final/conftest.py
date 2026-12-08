"""Final-stage fixtures reuse the Stage 4 app fixtures (FakeLLM + FakePoc4 + throwaway database)."""
from tests.stage4.conftest import bare_client, client, fake_llm, poc4  # noqa: F401

import pytest  # noqa: E402
from sqlalchemy import text  # noqa: E402


@pytest.fixture(autouse=True)
def _clean_reference_data(db_engine):
    """reference_data is global (not case-scoped), so tests must not see each other's rows."""
    with db_engine.begin() as conn:
        conn.execute(text("delete from poc6.reference_data"))
    yield
