"""Share a transaction between an Agent tool's mutation and its saved result."""

from contextlib import asynccontextmanager
from contextvars import ContextVar

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import User
from app.database.session import SessionLocal


tool_transaction: ContextVar[AsyncSession | None] = ContextVar("tool_transaction", default=None)


async def lock_user(db: AsyncSession, user_id: str) -> None:
    # Serialize this user's writes on SQLite and PostgreSQL.
    await db.execute(update(User).where(User.id == user_id).values(username=User.username))


@asynccontextmanager
async def mutation_session():
    session = tool_transaction.get()
    if session is not None:
        yield session
        await session.flush()
        return
    async with SessionLocal.begin() as session:
        yield session
