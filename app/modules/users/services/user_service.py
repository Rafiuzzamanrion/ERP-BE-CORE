from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import transaction
from app.core.pagination import ListQuery
from app.core.security import hash_password
from app.core.timezone import utcnow
from app.core.types import normalize_email, normalize_phone
from app.integrations.storage.cloudinary import StoredImage
from app.integrations.storage.images import swap_image
from app.modules.users.exceptions import (
    EmailTakenError,
    PhoneTakenError,
    UserNotFoundError,
)
from app.modules.users.models.user_model import User
from app.modules.users.repositories.user_repository import UserRepository
from app.modules.users.schemas.user_schema import ProfileUpdate


class UserService:
    """Global accounts. What a tenant may see or change is in MembershipService."""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.users = UserRepository(session)

    async def get(self, user_id: UUID) -> User:
        user = await self.users.get(user_id)
        if user is None:
            raise UserNotFoundError
        return user

    async def find(self, user_id: UUID) -> User | None:
        return await self.users.get(user_id)

    async def search_among(
        self, user_ids: set[UUID], search: str | None, query: ListQuery
    ) -> tuple[list[User], int]:
        return await self.users.search_among(user_ids, search, query)

    async def ids_matching(self, user_ids: set[UUID], search: str) -> set[UUID]:
        return await self.users.ids_matching(user_ids, search)

    async def get_many(self, user_ids: set[UUID | None]) -> dict[UUID, User]:
        return {user.id: user for user in await self.users.get_many(user_ids - {None})}

    async def find_by_email(self, email: str) -> User | None:
        return await self.users.get_by_email(email)

    async def find_by_identifier(self, identifier: str) -> User | None:
        """Look up by email or phone number, whichever was typed."""
        try:
            if "@" in identifier:
                return await self.users.get_by_email(normalize_email(identifier))
            return await self.users.get_by_phone(normalize_phone(identifier))
        except ValueError:
            return None

    async def create(
        self,
        *,
        email: str,
        name: str,
        phone: str | None = None,
        password: str | None = None,
    ) -> User:
        async with transaction(self.session):
            if await self.users.get_by_email(email):
                raise EmailTakenError
            await self._check_phone(phone, None)
            return await self.users.add(
                User(
                    email=email,
                    name=name,
                    phone=phone,
                    password_hash=await hash_password(password) if password else None,
                )
            )

    async def set_password(self, user_id: UUID, password: str) -> None:
        async with transaction(self.session):
            user = await self.get(user_id)
            user.password_hash = await hash_password(password)
            user.token_version += 1

    async def mark_email_verified(self, user_id: UUID) -> None:
        async with transaction(self.session):
            user = await self.get(user_id)
            user.email_verified_at = user.email_verified_at or utcnow()

    async def mark_login(self, user_id: UUID) -> None:
        async with transaction(self.session):
            (await self.get(user_id)).last_login_at = utcnow()

    async def update_profile(self, user_id: UUID, data: ProfileUpdate) -> User:
        async with transaction(self.session):
            user = await self.get(user_id)
            changes = data.model_dump(exclude_unset=True)
            await self._check_phone(changes.get("phone"), user_id)
            for name, value in changes.items():
                # Only the phone number can be cleared.
                if value is not None or name == "phone":
                    setattr(user, name, value)
        return user

    async def set_avatar(self, user_id: UUID, image: StoredImage | None) -> User:
        async with transaction(self.session):
            user = await self.get(user_id)
            swap_image(self.session, user, "avatar", image)
        return user

    async def _check_phone(self, phone: str | None, own_id: UUID | None) -> None:
        if phone:
            owner = await self.users.get_by_phone(phone)
            if owner and owner.id != own_id:
                raise PhoneTakenError
