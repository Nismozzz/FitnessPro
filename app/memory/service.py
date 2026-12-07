"""
长期事实记忆。

- 状态机：candidate（自动提取，待确认）→ active / rejected；active → archived（遗忘或被新事实替代）
- 来源：user_explicit（用户明确要求记住）/ auto_extracted / manual（用户在界面添加）
- scope=temporary 的记忆带有效期，过期后不再进入上下文
- 所有读写都限定 user_id，防止跨用户访问
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Literal

from sqlalchemy import delete, or_, select

from app.config import settings
from app.database.models import Memory
from app.database.session import SessionLocal
from app.database.mutation import lock_user, mutation_session
from app.llm.tokens import truncate_to_tokens
from app.memory.facts import (
    PROFILE_MEMORY_KINDS, STRUCTURED_KINDS, TEMPORARY_TEXT, FactInput,
    conflict_key, normalize, one_off_meal, parse_fact,
)
from app.utils.time import utcnow

MemoryKind = Literal[
    "injury", "goal", "preference", "equipment", "schedule", "body",
    "dietary_preference", "dietary_habit", "dietary_restriction", "other",
]
MemoryScope = Literal["long_term", "temporary"]

KIND_LABELS = {
    "injury": "伤病/身体限制",
    "goal": "目标",
    "preference": "偏好",
    "equipment": "器械条件",
    "schedule": "时间安排",
    "body": "身体数据",
    "dietary_preference": "饮食偏好",
    "dietary_habit": "饮食习惯",
    "dietary_restriction": "饮食限制",
    "other": "其他",
}

CANDIDATE = "candidate"
ACTIVE = "active"
REJECTED = "rejected"
ARCHIVED = "archived"


class MemoryOpError(Exception):
    pass


class MemoryNotFound(MemoryOpError):
    pass


class MemoryReviewChanged(MemoryOpError):
    pass


def _norm(text: str) -> str:
    return re.sub(r"[\W_]+", "", text.lower())


def memory_to_dict(m: Memory) -> dict[str, Any]:
    return {
        "id": m.id,
        "kind": m.kind,
        "content": m.content,
        "scope": m.scope,
        "status": m.status,
        "source": m.source,
        "supersedes_id": m.supersedes_id,
        "replaces_ids": m.replaces_ids or [],
        "fact": m.fact,
        "expires_at": m.expires_at.isoformat() if m.expires_at else None,
        "confirmed_at": m.confirmed_at.isoformat() if m.confirmed_at else None,
        "created_at": m.created_at.isoformat() if m.created_at else None,
        "updated_at": m.updated_at.isoformat() if m.updated_at else None,
    }


def _unexpired(m: Memory, now) -> bool:
    return m.expires_at is None or m.expires_at > now


def _same_slot(a: Memory, b: Memory) -> bool:
    return (
        a.conflict_key is not None and a.conflict_key == b.conflict_key
        and a.kind == b.kind and a.scope == b.scope
    )


def _overlapping_injury(a: Memory, b: Memory) -> bool:
    if a.kind != "injury" or b.kind != "injury" or a.scope != b.scope or not a.fact or not b.fact:
        return False
    left, right = a.fact, b.fact
    return (
        left["part"] == right["part"]
        and (left["side"] == right["side"] or {None, "both"}.intersection((left["side"], right["side"])))
        and (left["issue"] == right["issue"] or None in (left["issue"], right["issue"]))
        and left["state"] != right["state"]
    )


def _opposite_meal_sources(a: Memory, b: Memory) -> bool:
    if a.kind != b.kind or a.kind != "dietary_habit" or not a.fact or not b.fact:
        return False
    keys = ("context", "meal", "dimension", "value")
    return (
        a.fact["dimension"] == "source"
        and a.fact["state"] != b.fact["state"]
        and all(a.fact[key] == b.fact[key] for key in keys)
    )


def _replaces_slot(a: Memory, b: Memory) -> bool:
    return _same_slot(a, b) or (a.scope == b.scope and _opposite_meal_sources(a, b))


def current_memories(rows: list[Memory], issues: dict[str, str]) -> list[Memory]:
    valid = [m for m in rows if m.id not in issues]
    temporary = [m for m in valid if m.scope == "temporary" and m.fact]
    temporary_slots = {(m.kind, m.conflict_key) for m in temporary}
    return [
        m for m in valid
        if m.scope == "temporary" or m.kind in {"injury", "goal"} or (
            (m.kind, m.conflict_key) not in temporary_slots
            and not any(_opposite_meal_sources(m, short) for short in temporary)
        )
    ]


@dataclass
class MemoryReview:
    replaces: list[Memory]
    needs_clarification: bool

    def token(self, candidate: Memory) -> str:
        versions = sorted((m.id, m.updated_at.isoformat()) for m in self.replaces)
        payload = json.dumps([candidate.id, candidate.updated_at.isoformat(), versions])
        return hashlib.sha256(payload.encode()).hexdigest()


def _review(candidate: Memory, current: Iterable[Memory]) -> MemoryReview:
    replaces = []
    needs_clarification = candidate.kind in STRUCTURED_KINDS and not candidate.fact
    for old in current:
        if old.id == candidate.id:
            continue
        if old.id == candidate.edit_of_id or _replaces_slot(candidate, old):
            replaces.append(old)
        elif candidate.kind not in STRUCTURED_KINDS and old.id == candidate.supersedes_id:
            replaces.append(old)
        elif _overlapping_injury(candidate, old):
            needs_clarification = True
    return MemoryReview(replaces, needs_clarification)


def active_issues(active: list[Memory]) -> dict[str, str]:
    issues = {}
    structured = [m for m in active if m.kind in STRUCTURED_KINDS]
    for index, m in enumerate(structured):
        if not m.fact:
            issues[m.id] = "clarify"
            continue
        for other in structured[index + 1:]:
            if _replaces_slot(m, other) or _overlapping_injury(m, other):
                issues[m.id] = issues[other.id] = "conflict"
    return issues


class MemoryService:
    async def active_profile_memories(self, db, user_id: str, now) -> list[Memory]:
        stmt = select(Memory).where(
            Memory.user_id == user_id,
            Memory.kind.in_(PROFILE_MEMORY_KINDS),
            Memory.status == ACTIVE,
            or_(Memory.expires_at.is_(None), Memory.expires_at > now),
        ).order_by(Memory.updated_at, Memory.id)
        return list((await db.execute(stmt)).scalars())

    async def replace_profile_facts(
        self, db, user_id: str, kind: str, entries: list[tuple[str, dict | None]], now,
        *, location: str | None = None,
    ) -> bool:
        """An explicit profile save confirms its list under the caller's user lock."""
        live = await self._live(db, user_id, now, kind=kind)
        current = [
            m for m in live if m.scope == "long_term" and (
                kind != "equipment" or (m.fact or {}).get("location") == location
            )
        ]
        desired = []
        for content, fact in entries:
            item = Memory(
                user_id=user_id, kind=kind, content=content, scope="long_term",
                status=ACTIVE if fact else CANDIDATE, source="profile",
                fact=fact, conflict_key=conflict_key(fact), created_at=now, updated_at=now,
            )
            if any(_replaces_slot(item, other) and item.fact != other.fact for other in desired):
                raise MemoryOpError("画像中包含互相冲突的记忆，请保留当前状态后再保存。")
            if not any(item.fact == other.fact and (item.fact or item.content == other.content) for other in desired):
                desired.append(item)

        unclear = any(item.fact is None for item in desired)
        retained = set()
        for item in desired:
            if not item.fact:
                if not any(m.fact is None and m.content == item.content for m in current):
                    db.add(item)
                continue
            matching = [m for m in current if _replaces_slot(item, m)]
            active = [m for m in matching if m.status == ACTIVE]
            if len(active) == 1 and active[0].fact == item.fact and active[0].content == item.content:
                retained.add(active[0].id)
                continue
            self._activate(item, active, now)
            retained.update(m.id for m in active)
            db.add(item)
        for old in current:
            if not unclear and old.id not in retained:
                old.status = ARCHIVED
                old.updated_at = now
        return unclear

    async def _live(self, db, user_id: str, now, *, kind: str | None = None) -> list[Memory]:
        stmt = select(Memory).where(
            Memory.user_id == user_id,
            Memory.status.in_([ACTIVE, CANDIDATE]),
            or_(Memory.expires_at.is_(None), Memory.expires_at > now),
        )
        if kind is not None:
            stmt = stmt.where(Memory.kind == kind)
        stmt = stmt.order_by(Memory.updated_at.desc(), Memory.id)
        return list((await db.execute(stmt)).scalars())

    async def _owned(self, db, user_id: str, memory_id: str) -> Memory | None:
        stmt = select(Memory).where(Memory.id == memory_id, Memory.user_id == user_id)
        return (await db.execute(stmt)).scalar_one_or_none()

    async def list(self, user_id: str, statuses: Iterable[str] | None = None) -> list[Memory]:
        async with SessionLocal() as db:
            stmt = select(Memory).where(Memory.user_id == user_id)
            if statuses:
                stmt = stmt.where(Memory.status.in_(list(statuses)))
            stmt = stmt.order_by(Memory.updated_at.desc())
            return list((await db.execute(stmt)).scalars().all())

    async def list_for_review(self, user_id: str, statuses: Iterable[str] | None) -> list[dict[str, Any]]:
        rows = await self.list(user_id)
        now = utcnow()
        active = [m for m in rows if m.status == ACTIVE and _unexpired(m, now)]
        issues = active_issues(active)
        result = []
        for m in rows:
            if statuses and m.status not in statuses:
                continue
            item = memory_to_dict(m)
            if m.status == CANDIDATE:
                review = _review(m, active)
                item.update(
                    replaces=[{"id": old.id, "content": old.content} for old in review.replaces],
                    needs_clarification=review.needs_clarification,
                    review_token=review.token(m),
                )
            elif m.status == ACTIVE:
                item["review_issue"] = issues.get(m.id)
            result.append(item)
        return result

    async def add(
        self,
        user_id: str,
        *,
        kind: str,
        content: str,
        scope: str = "long_term",
        status: str = CANDIDATE,
        source: str,
        source_session_id: str | None = None,
        supersedes_id: str | None = None,
        fact: FactInput | None = None,
    ) -> tuple[Memory, bool]:
        """新增记忆，返回 (记忆, 是否新建)。内容重复时返回已有记录。"""
        if kind not in KIND_LABELS:
            raise MemoryOpError(f"未知记忆类型：{kind}")
        content = content.strip()[:500]
        if not content:
            raise MemoryOpError("记忆内容不能为空")
        if kind == "dietary_habit" and one_off_meal(content):
            raise MemoryOpError("请填写反复出现的用餐习惯。")
        if kind in (PROFILE_MEMORY_KINDS | {"preference"}) and TEMPORARY_TEXT.search(normalize(content)):
            scope = "temporary"
        async with mutation_session() as db:
            await lock_user(db, user_id)
            now = utcnow()
            if kind in STRUCTURED_KINDS:
                memory = Memory(
                    user_id=user_id, kind=kind, content=content, scope=scope, status=status,
                    source=source, source_session_id=source_session_id, created_at=now, updated_at=now,
                    expires_at=now + timedelta(days=settings.memory.temporary_ttl_days)
                    if scope == "temporary" else None,
                )
                return await self._add_structured(db, memory, parse_fact(kind, content, fact), now)

            if supersedes_id:
                prior = await self._owned(db, user_id, supersedes_id)
                if prior is None or prior.kind != kind or prior.scope != scope:
                    supersedes_id = None

            existing = await self._live(db, user_id, now, kind=kind)
            for m in existing:
                if m.scope == scope and _norm(m.content) == _norm(content):
                    if status == ACTIVE and m.status == CANDIDATE:
                        m.status = ACTIVE
                        m.confirmed_at = now
                        m.updated_at = now
                        if old_id := supersedes_id or m.supersedes_id:
                            if old_id != m.id:
                                m.supersedes_id = old_id
                                await self._archive_superseded(db, user_id, old_id, now)
                    return m, False

            memory = Memory(
                user_id=user_id,
                kind=kind,
                content=content,
                scope=scope,
                status=status,
                source=source,
                source_session_id=source_session_id,
                supersedes_id=supersedes_id,
                expires_at=(
                    now + timedelta(days=settings.memory.temporary_ttl_days)
                    if scope == "temporary"
                    else None
                ),
                confirmed_at=now if status == ACTIVE else None,
                created_at=now,
                updated_at=now,
            )
            db.add(memory)
            if status == ACTIVE and supersedes_id:
                await self._archive_superseded(db, user_id, supersedes_id, now)
            return memory, True

    async def _add_structured(self, db, memory: Memory, fact: dict | None, now) -> tuple[Memory, bool]:
        memory.fact, memory.conflict_key = fact, conflict_key(fact)
        existing = await self._live(db, memory.user_id, now, kind=memory.kind)
        current = [m for m in existing if m.status == ACTIVE]
        review = _review(memory, current)
        if review.needs_clarification or review.replaces:
            memory.status = CANDIDATE
        if not memory.edit_of_id:
            for old in existing:
                if old.scope != memory.scope or old.edit_of_id:
                    continue
                same_fact = fact is not None and old.fact == fact
                same_text = old.fact == fact and _norm(old.content) == _norm(memory.content)
                if not (same_fact or same_text):
                    continue
                if old.status == ACTIVE and len(review.replaces) > 1:
                    continue  # Allow a candidate to resolve existing duplicate active rows.
                if old.status == CANDIDATE and memory.status == ACTIVE:
                    self._activate(old, [], now)
                return old, False
        if memory.status == ACTIVE:
            memory.confirmed_at = now
        memory.replaces_ids = [old.id for old in review.replaces]
        memory.supersedes_id = next(iter(memory.replaces_ids), None)
        db.add(memory)
        return memory, True

    @staticmethod
    def _activate(memory: Memory, replaces: list[Memory], now) -> None:
        for old in replaces:
            old.status = ARCHIVED
            old.updated_at = now
        memory.status = ACTIVE
        memory.confirmed_at = memory.updated_at = now
        memory.replaces_ids = [old.id for old in replaces]
        memory.supersedes_id = next(iter(memory.replaces_ids), None)

    async def _archive_superseded(self, db, user_id: str, memory_id: str, now) -> None:
        old = await self._owned(db, user_id, memory_id)
        if old is not None and old.status in (ACTIVE, CANDIDATE):
            old.status = ARCHIVED
            old.updated_at = now

    async def confirm(self, user_id: str, memory_id: str, *, review_token: str | None = None) -> Memory:
        async with mutation_session() as db:
            await lock_user(db, user_id)
            m = await self._owned(db, user_id, memory_id)
            if m is None:
                raise MemoryNotFound("记忆不存在")
            if m.status == ACTIVE:
                return m
            if m.status != CANDIDATE:
                raise MemoryOpError("只能确认“待确认”状态的记忆")
            now = utcnow()
            if not _unexpired(m, now):
                raise MemoryOpError("该记忆已过期")
            if m.kind in STRUCTURED_KINDS:
                live = await self._live(db, user_id, now, kind=m.kind)
                review = _review(m, (old for old in live if old.status == ACTIVE))
                if review.needs_clarification:
                    raise MemoryReviewChanged("请先补充「我的记忆」中提示的具体信息，再确认这条记忆。")
                if (review.replaces or m.replaces_ids or m.edit_of_id or review_token) and review_token != review.token(m):
                    raise MemoryReviewChanged("请在「我的记忆」核对最新替换内容后确认。")
                self._activate(m, review.replaces, now)
                return m
            m.status = ACTIVE
            m.confirmed_at = now
            m.updated_at = now
            if m.supersedes_id:
                await self._archive_superseded(db, user_id, m.supersedes_id, now)
            return m

    async def _set_status(self, user_id: str, memory_id: str, status: str, allowed: set[str]) -> Memory:
        async with mutation_session() as db:
            await lock_user(db, user_id)
            m = await self._owned(db, user_id, memory_id)
            if m is None:
                raise MemoryNotFound("记忆不存在")
            if m.status not in allowed:
                raise MemoryOpError(f"当前状态 {m.status} 不能变更为 {status}")
            m.status = status
            m.updated_at = utcnow()
            return m

    async def reject(self, user_id: str, memory_id: str) -> Memory:
        return await self._set_status(user_id, memory_id, REJECTED, {CANDIDATE})

    async def archive(self, user_id: str, memory_id: str) -> Memory:
        return await self._set_status(user_id, memory_id, ARCHIVED, {ACTIVE, CANDIDATE})

    async def update_content(
        self, user_id: str, memory_id: str, content: str, fact: FactInput | None = None,
    ) -> Memory:
        content = content.strip()[:500]
        if not content:
            raise MemoryOpError("记忆内容不能为空")
        async with mutation_session() as db:
            await lock_user(db, user_id)
            m = await self._owned(db, user_id, memory_id)
            if m is None:
                raise MemoryNotFound("记忆不存在")
            now = utcnow()
            if m.kind in STRUCTURED_KINDS:
                if m.kind == "dietary_habit" and one_off_meal(content):
                    raise MemoryOpError("请填写反复出现的用餐习惯。")
                parsed = parse_fact(m.kind, content, fact)
                scope, expires_at = m.scope, m.expires_at
                if m.kind in (PROFILE_MEMORY_KINDS | {"preference"}) and TEMPORARY_TEXT.search(normalize(content)):
                    scope = "temporary"
                    expires_at = expires_at or now + timedelta(days=settings.memory.temporary_ttl_days)
                if m.status == ACTIVE:
                    pending = Memory(
                        user_id=user_id, kind=m.kind, scope=scope, content=content,
                        status=CANDIDATE, source="manual", edit_of_id=m.id if scope == m.scope else None,
                        expires_at=expires_at, created_at=now, updated_at=now,
                    )
                    pending, _ = await self._add_structured(db, pending, parsed, now)
                    return pending
                if m.scope != scope:
                    m.edit_of_id = None
                m.scope, m.expires_at = scope, expires_at
                m.fact, m.conflict_key = parsed, conflict_key(parsed)
                if m.status == CANDIDATE:
                    live = await self._live(db, user_id, now, kind=m.kind)
                    review = _review(m, (old for old in live if old.status == ACTIVE))
                    m.replaces_ids = [old.id for old in review.replaces]
                    m.supersedes_id = next(iter(m.replaces_ids), None)
            m.content = content
            m.updated_at = now
            return m

    async def delete(self, user_id: str, memory_id: str) -> bool:
        async with mutation_session() as db:
            await lock_user(db, user_id)
            result = await db.execute(
                delete(Memory).where(Memory.id == memory_id, Memory.user_id == user_id)
            )
            return result.rowcount > 0

    async def for_prompt(self, user_id: str) -> tuple[list[Memory], list[Memory]]:
        """返回 (已确认记忆, 近期待确认记忆)，均排除已过期的临时记忆。"""
        cfg = settings.memory
        now = utcnow()
        not_expired = or_(Memory.expires_at.is_(None), Memory.expires_at > now)
        async with SessionLocal() as db:
            active = (
                await db.execute(
                    select(Memory)
                    .where(Memory.user_id == user_id, Memory.status == ACTIVE, not_expired)
                    .order_by(Memory.kind, Memory.updated_at.desc())
                )
            ).scalars().all()
            candidates = (
                await db.execute(
                    select(Memory)
                    .where(
                        Memory.user_id == user_id,
                        Memory.status == CANDIDATE,
                        not_expired,
                        Memory.created_at >= now - timedelta(days=cfg.candidate_window_days),
                    )
                    .order_by(Memory.created_at.desc())
                    .limit(cfg.max_candidates_in_prompt)
                )
            ).scalars().all()
        issues = active_issues(list(active))
        usable = current_memories(list(active), issues)
        return usable[:cfg.max_active_in_prompt], list(candidates)


def render_memories(active: list[Memory], candidates: list[Memory], max_tokens: int) -> str:
    lines: list[str] = []
    if active:
        lines.append("## 关于用户的长期记忆（用户已确认）")
        for m in active:
            suffix = f"（临时，{m.expires_at:%m-%d} 前有效）" if m.expires_at else ""
            lines.append(f"- [{m.id}] {KIND_LABELS.get(m.kind, m.kind)}：{m.content}{suffix}")
    if candidates:
        lines.append(
            "## 待确认的记忆（仅供求证，不是当前事实，不得据此更改训练建议）"
        )
        for m in candidates:
            guidance = ""
            if m.kind in STRUCTURED_KINDS:
                guidance = "（可在「我的记忆」核对并确认）"
            lines.append(f"- [{m.id}] {KIND_LABELS.get(m.kind, m.kind)}：{m.content}{guidance}")
    if not lines:
        return ""
    return truncate_to_tokens("\n".join(lines), max_tokens)


memory_service = MemoryService()
