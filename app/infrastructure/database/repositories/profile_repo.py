from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities.profile import FEATURES, Feature, UserProfile
from app.infrastructure.database.models import UserFeature, UserProfile as UserProfileORM


class ProfileRepo:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_or_create(self, user_id: int) -> UserProfile:
        profile = await self._session.get(UserProfileORM, user_id)
        if profile is None:
            profile = UserProfileORM(user_id=user_id)
            self._session.add(profile)
            await self._session.flush()
        return await self._to_domain(profile)

    async def is_enabled(self, user_id: int, feature: Feature) -> bool:
        stmt = select(UserFeature.enabled).where(
            UserFeature.user_id == user_id, UserFeature.feature == feature
        )
        return bool((await self._session.execute(stmt)).scalar_one_or_none())

    async def set_feature(self, user_id: int, feature: Feature, enabled: bool) -> UserProfile:
        await self.get_or_create(user_id)
        item = await self._session.get(UserFeature, {"user_id": user_id, "feature": feature})
        if item is None:
            item = UserFeature(user_id=user_id, feature=feature, enabled=enabled)
            self._session.add(item)
        else:
            item.enabled = enabled
        await self._session.flush()
        profile = await self._session.get(UserProfileORM, user_id)
        assert profile is not None
        return await self._to_domain(profile)

    async def set_timezone(self, user_id: int, timezone: str) -> UserProfile:
        profile = await self._session.get(UserProfileORM, user_id)
        if profile is None:
            await self.get_or_create(user_id)
            profile = await self._session.get(UserProfileORM, user_id)
        assert profile is not None
        profile.timezone = timezone
        await self._session.flush()
        return await self._to_domain(profile)

    async def _to_domain(self, profile: UserProfileORM) -> UserProfile:
        stmt = select(UserFeature.feature).where(
            UserFeature.user_id == profile.user_id, UserFeature.enabled.is_(True)
        )
        enabled = frozenset((await self._session.execute(stmt)).scalars().all())
        return UserProfile(
            user_id=profile.user_id,
            display_name=profile.display_name,
            timezone=profile.timezone,
            language=profile.language,
            enabled_features=frozenset(feature for feature in enabled if feature in FEATURES),
        )
