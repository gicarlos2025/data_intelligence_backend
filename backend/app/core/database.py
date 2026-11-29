from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from uuid import UUID

from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.orm import Session

from app.core.config import get_settings


@lru_cache
def get_engine() -> Engine:
    return create_engine(
        get_settings().database_url.get_secret_value(),
        pool_pre_ping=True,
        connect_args={"connect_timeout": 3},
        hide_parameters=True,
    )


@contextmanager
def tenant_session(
    tenant_id: UUID,
    user_id: UUID | None = None,
    session_id: UUID | None = None,
    *,
    connection: Connection | None = None,
) -> Iterator[Session]:
    with (
        Session(
            connection if connection is not None else get_engine(), expire_on_commit=False
        ) as session,
        session.begin(),
    ):
        session.execute(
            text(
                "SELECT set_config('di.tenant_id', :tenant, true),"
                " set_config('di.user_id', :user_id, true),"
                " set_config('di.session_id', :session_id, true)"
            ),
            {
                "tenant": str(tenant_id),
                "user_id": str(user_id) if user_id else "",
                "session_id": str(session_id) if session_id else "",
            },
        )
        yield session
