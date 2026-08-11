import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import TYPE_CHECKING

from sqlalchemy import String
from sqlmodel import Field, Relationship, SQLModel

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.videos.model import VideoJob


class KeyProvider(str, Enum):
    OPENAI = "openai"
    OPENAI_SORA = "openai_sora"
    ELEVENLABS = "elevenlabs"
    SERPAPI = "serpapi"
    ANTHROPIC = "anthropic"
    GEMINI = "gemini"
    STABILITY = "stability"
    RUNWAY = "runway"
    REPLICATE = "replicate"


class User(SQLModel, table=True):
    __tablename__ = "users"

    id: uuid.UUID = Field(
        default_factory=uuid.uuid4, primary_key=True, index=True
    )
    email: str = Field(unique=True, index=True, nullable=False)
    hashed_password: str = Field(nullable=False)
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc).replace(tzinfo=None)
    )

    # Relationships
    api_keys: list["UserAPIKey"] = Relationship(
        back_populates="user",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )
    video_jobs: list["VideoJob"] = Relationship(
        back_populates="user",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )


class UserAPIKey(SQLModel, table=True):
    __tablename__ = "user_api_keys"

    id: uuid.UUID = Field(
        default_factory=uuid.uuid4, primary_key=True, index=True
    )
    user_id: uuid.UUID = Field(
        foreign_key="users.id", index=True, nullable=False
    )
    provider: KeyProvider = Field(
        sa_type=String, index=True, nullable=False
    )
    encrypted_key: str = Field(nullable=False)
    key_fingerprint: str = Field(nullable=False)
    label: str | None = Field(
        default=None,
        max_length=100,
        description="Optional friendly name for this key, e.g. 'Production OpenAI'"
    )
    is_active: bool = Field(default=True, nullable=False)
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc).replace(tzinfo=None)
    )
    updated_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc).replace(tzinfo=None)
    )

    # Relationship
    user: User | None = Relationship(back_populates="api_keys")

    # ── Bulk helpers ───────────────────────────────────────────────────────

    @classmethod
    async def bulk_upsert(
        cls,
        session: "AsyncSession",
        user_id: uuid.UUID,
        keys: list[dict],
    ) -> list[dict]:
        """
        Bulk upsert API keys for a user.

        Each dict in `keys` must have:
            provider (KeyProvider), encrypted_key (str),
            key_fingerprint (str), label (str | None)

        Returns a list of result dicts:
            {provider, label, success, key_fingerprint?, error?}
        """
        from sqlmodel import select

        results: list[dict] = []
        succeeded = 0
        now = datetime.now(timezone.utc).replace(tzinfo=None)

        for key_item in keys:
            try:
                provider = key_item["provider"]
                encrypted_key = key_item["encrypted_key"]
                fingerprint = key_item["key_fingerprint"]
                label = key_item.get("label")

                # Check for existing key for this provider
                stmt = select(cls).where(
                    cls.user_id == user_id,
                    cls.provider == provider,
                )
                existing = (await session.exec(stmt)).first()

                if existing:
                    existing.encrypted_key = encrypted_key
                    existing.key_fingerprint = fingerprint
                    existing.label = label
                    existing.updated_at = now
                    session.add(existing)
                else:
                    new_key = cls(
                        user_id=user_id,
                        provider=provider,
                        encrypted_key=encrypted_key,
                        key_fingerprint=fingerprint,
                        label=label,
                        is_active=True,
                        updated_at=now,
                    )
                    session.add(new_key)

                results.append({
                    "provider": provider,
                    "label": label,
                    "success": True,
                    "key_fingerprint": fingerprint,
                })
                succeeded += 1

            except Exception as e:  # noqa: BLE001
                results.append({
                    "provider": key_item.get("provider"),
                    "label": key_item.get("label"),
                    "success": False,
                    "error": str(e),
                })

        # Single commit for the entire batch
        await session.commit()

        return results
