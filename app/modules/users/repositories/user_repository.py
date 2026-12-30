from datetime import datetime
from uuid import UUID

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.orm import contains_eager

from app.core.base_repository import BaseRepository, sort_by
from app.core.pagination import ListQuery
from app.modules.users.constants import MembershipStatus
from app.modules.users.models.user_model import Membership, User
from app.modules.users.schemas.user_schema import UserListQuery


class UserRepository(BaseRepository[User]):
    model = User

    async def get_by_email(self, email: str) -> User | None:
        return await self.session.scalar(self.query().where(User.email == email))

    async def get_by_phone(self, phone: str) -> User | None:
        return await self.session.scalar(self.query().where(User.phone == phone))

    async def search_among(
        self, user_ids: set[UUID], search: str | None, query: ListQuery
    ) -> tuple[list[User], int]:
        statement = self.query().where(User.id.in_(user_ids))
        if search:
            statement = statement.where(self._matches(search))
        return await self.page(statement.order_by(User.name, User.id), query)

    async def ids_matching(self, user_ids: set[UUID], search: str) -> set[UUID]:
        statement = select(User.id).where(User.id.in_(user_ids), self._matches(search))
        return set(await self.session.scalars(statement))

    async def get_many(self, user_ids: set[UUID]) -> list[User]:
        return await self.all(self.query().where(User.id.in_(user_ids)))

    @staticmethod
    def _matches(search: str) -> ColumnElement[bool]:
        return User.name.icontains(search, autoescape=True) | User.email.icontains(
            search, autoescape=True
        )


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
        self,
        query: UserListQuery,
        *,
        only_user_id: UUID | None,
        only_ids: set[UUID] | None,
    ) -> tuple[list[Membership], int]:
        statement = (
            self.query().join(Membership.user).options(contains_eager(Membership.user))
        )
        if only_user_id:
            statement = statement.where(Membership.user_id == only_user_id)
        if only_ids is not None:
            statement = statement.where(Membership.id.in_(only_ids))
        if query.status:
            statement = statement.where(Membership.status == query.status)
        if query.search:
            statement = statement.where(
                User.name.icontains(query.search, autoescape=True)
                | Membership.display_name.icontains(query.search, autoescape=True)
                | User.email.icontains(query.search, autoescape=True)
            )
        order = sort_by(
            query.sort,
            {
                "name": func.lower(func.coalesce(Membership.display_name, User.name)),
                "email": User.email,
                "joined_at": Membership.joined_at,
            },
        )
        return await self.page(statement.order_by(order, Membership.id), query)

    async def active_user_ids(
        self,
        *,
        membership_ids: set[UUID] | None = None,
        user_ids: set[UUID] | None = None,
    ) -> set[UUID]:
        statement = self.query().where(Membership.status == MembershipStatus.ACTIVE)
        if membership_ids is not None:
            statement = statement.where(Membership.id.in_(membership_ids))
        if user_ids is not None:
            statement = statement.where(Membership.user_id.in_(user_ids))
        return {membership.user_id for membership in await self.all(statement)}

    async def count_seats(self) -> int:
        """Everyone who takes up a place in the plan: active or invited."""
        statement = select(func.count()).select_from(
            self.query()
            .where(Membership.status != MembershipStatus.DEACTIVATED)
            .subquery()
        )
        return await self.session.scalar(statement) or 0

    async def lock_invited_before(self, moment: datetime) -> list[Membership]:
        # Rows from before the column existed have no invited_at.
        sent_at = func.coalesce(Membership.invited_at, Membership.created_at)
        return await self.all(
            self.query()
            .where(Membership.status == MembershipStatus.INVITED, sent_at < moment)
            .with_for_update(of=Membership)
            .execution_options(populate_existing=True)
        )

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
