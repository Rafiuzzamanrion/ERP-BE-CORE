from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import contains_eager

from app.core.base_repository import BaseRepository
from app.modules.users.constants import MembershipStatus
from app.modules.users.models.user_model import Membership, User
from app.modules.users.schemas.user_schema import UserListQuery


class UserRepository(BaseRepository[User]):
    model = User

    async def get_by_email(self, email: str) -> User | None:
        return await self.session.scalar(self.query().where(User.email == email))

    async def get_by_phone(self, phone: str) -> User | None:
        return await self.session.scalar(self.query().where(User.phone == phone))


class MembershipRepository(BaseRepository[Membership]):
    model = Membership

    async def get_for_user(self, user_id: UUID) -> Membership | None:
        return await self.session.scalar(
            self.query().where(Membership.user_id == user_id)
        )

    async def list_of_user(self, user_id: UUID) -> list[Membership]:
        """One person's memberships in every tenant.

        The only query without a tenant filter. It needs `set_identity`: the database
        policy then shows that person's own rows, read-only, and nobody else's.
        """
        return await self.all(
            select(Membership)
            .where(Membership.user_id == user_id)
            .order_by(Membership.id)
        )

    async def list_page(
        self, query: UserListQuery, only_user_id: UUID | None
    ) -> tuple[list[Membership], int]:
        statement = (
            self.query().join(Membership.user).options(contains_eager(Membership.user))
        )
        if only_user_id:
            statement = statement.where(Membership.user_id == only_user_id)
        if query.status:
            statement = statement.where(Membership.status == query.status)
        if query.search:
            statement = statement.where(
                User.name.icontains(query.search, autoescape=True)
                | Membership.display_name.icontains(query.search, autoescape=True)
                | User.email.icontains(query.search, autoescape=True)
            )
        return await self.page(statement.order_by(User.name, Membership.id), query)

    async def lock_active(self, membership_ids: set[UUID]) -> list[Membership]:
        """Lock the active ones, so two requests cannot both remove "the other" one."""
        return await self.all(
            self.query()
            .where(
                Membership.id.in_(membership_ids),
                Membership.status == MembershipStatus.ACTIVE,
            )
            .order_by(Membership.id)
            .with_for_update(of=Membership)
            .execution_options(populate_existing=True)
        )
