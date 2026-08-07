from __future__ import annotations

from sqlalchemy import select

from app.db.models.system import FeatureFlag, SystemSetting
from app.db.session import retry_on_transient_db_error
from app.repositories.base import BaseRepository


class SystemSettingRepository(BaseRepository[SystemSetting]):
    model = SystemSetting

    @retry_on_transient_db_error()
    async def get_by_key(self, key: str) -> SystemSetting | None:
        stmt = select(SystemSetting).where(SystemSetting.key == key)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()


class FeatureFlagRepository(BaseRepository[FeatureFlag]):
    model = FeatureFlag

    @retry_on_transient_db_error()
    async def get_by_key(self, key: str) -> FeatureFlag | None:
        stmt = select(FeatureFlag).where(FeatureFlag.key == key)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()
