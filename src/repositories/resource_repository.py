"""Репозиторий переговорок."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import Resource, ResourceEquipment


class ResourceRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(self, resource_id: int) -> Resource | None:
        return await self._session.get(Resource, resource_id)

    async def create(self, resource: Resource) -> Resource:
        self._session.add(resource)
        await self._session.flush()
        return resource

    async def list_resources(
        self,
        *,
        is_active: bool | None,
        equipment: str | None,
        limit: int,
        offset: int,
    ) -> tuple[list[Resource], int]:
        conditions = []
        if is_active is not None:
            conditions.append(Resource.is_active.is_(is_active))
        if equipment is not None:
            # Фильтр расширения: переговорка имеет хотя бы одну запись
            # оборудования с нужным кодом. EXISTS одним запросом, без N+1.
            equipment_exists = (
                select(ResourceEquipment.id)
                .where(
                    ResourceEquipment.resource_id == Resource.id,
                    ResourceEquipment.equipment == equipment,
                )
                .exists()
            )
            conditions.append(equipment_exists)

        count_stmt = select(func.count()).select_from(Resource).where(*conditions)
        total = await self._session.scalar(count_stmt) or 0

        stmt = select(Resource).where(*conditions).order_by(Resource.id).limit(limit).offset(offset)
        result = await self._session.execute(stmt)
        return list(result.scalars().all()), int(total)
