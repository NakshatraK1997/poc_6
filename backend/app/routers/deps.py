from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Header, Query, Request, Response
from sqlalchemy.orm import Session

from app.security import get_actor

Actor = Annotated[str | None, Depends(get_actor)]


def get_session(request: Request) -> Iterator[Session]:
    session = request.app.state.session_factory()
    try:
        yield session
    finally:
        session.close()  # an uncommitted transaction (any error path) is rolled back


DbSession = Annotated[Session, Depends(get_session)]
IfMatch = Annotated[str | None, Header(alias="If-Match")]
ExpectedRevisionQuery = Annotated[int | None, Query(ge=1, description="Alternative to the If-Match header")]


def set_revision_header(response: Response, revision: int) -> None:
    response.headers["X-Case-Revision"] = str(revision)


def get_llm(request: Request):
    """The LLM client (tests inject a fake through create_app). Raises LLMNotConfiguredError -> 503 llm_not_configured."""
    app = request.app
    if app.state.llm is None:
        from app.services.llm import build_llm

        app.state.llm = build_llm(app.state.settings)
    return app.state.llm


Llm = Annotated[object, Depends(get_llm)]


def optional_revision(body_value: int | None, if_match: str | None) -> int | None:
    from app.services.common import resolve_revision

    if body_value is None and if_match is None:
        return None
    return resolve_revision(body_value, if_match)


def get_poc4(request: Request):
    """The POC 4 read-only client (tests inject one through create_app). Built from POC4_* settings on first use."""
    app = request.app
    if app.state.poc4 is None:
        from app.adapters.poc4 import Poc4Client

        st = app.state.settings
        app.state.poc4 = Poc4Client(st.poc4_base_url, timeout=st.poc4_timeout_seconds, max_retries=st.poc4_max_retries, backoff=st.poc4_retry_backoff_seconds)
    return app.state.poc4


Poc4 = Annotated[object, Depends(get_poc4)]
