from datetime import datetime

from app.core.base_repository import BaseRepository
from app.core.pagination import ListQuery
from app.modules.hrm_core.constants import ImportStatus
from app.modules.hrm_core.models.import_model import EmployeeImport


class ImportRepository(BaseRepository[EmployeeImport]):
    model = EmployeeImport

    async def list_page(self, query: ListQuery) -> tuple[list[EmployeeImport], int]:
        return await self.page(self.query().order_by(EmployeeImport.id.desc()), query)

    async def with_file_before(self, moment: datetime) -> list[EmployeeImport]:
        return await self.all(
            self.query().where(
                EmployeeImport.storage_key.is_not(None),
                EmployeeImport.created_at < moment,
            )
        )

    async def stuck_since(self, moment: datetime) -> list[EmployeeImport]:
        return await self.all(
            self.query().where(
                EmployeeImport.status == ImportStatus.IMPORTING,
                EmployeeImport.started_at < moment,
            )
        )
