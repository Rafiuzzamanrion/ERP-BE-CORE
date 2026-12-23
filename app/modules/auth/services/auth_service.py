from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import get_context
from app.core.database import on_commit, transaction
from app.core.queue import enqueue_job
from app.core.rate_limiter import hit
from app.core.security import hash_token, verify_password
from app.core.tenancy import set_tenant
from app.modules.audit.services.audit_service import AuditService
from app.modules.auth.constants import (
    LEGAL_VERSION,
    LOGIN_LIMIT,
    RESET_LIMIT,
    ConsentDocument,
    LinkPurpose,
)
from app.modules.auth.exceptions import (
    InvalidCredentialsError,
    InvalidCurrentPasswordError,
    InvalidLinkError,
    PasswordRequiredError,
)
from app.modules.auth.models.auth_model import ConsentRecord
from app.modules.auth.repositories.auth_repository import ConsentRecordRepository
from app.modules.auth.schemas.auth_schema import (
    ChallengePublic,
    InviteAccept,
    LoginInput,
    MePublic,
    PasswordChange,
    PasswordReset,
    Principal,
    RegisterInput,
    SignInResult,
    TenantOption,
    TokenPair,
    TwoFactorVerify,
)
from app.modules.auth.services.link_service import LinkService
from app.modules.auth.services.session_service import SessionService
from app.modules.auth.services.two_factor_service import TwoFactorService
from app.modules.notifications.services.email_service import EmailService
from app.modules.rbac.constants import OWNER_ROLE
from app.modules.rbac.services.rbac_service import RbacService
from app.modules.tenants.constants import TRIAL_PLAN, TenantStatus
from app.modules.tenants.services.tenant_service import TenantService
from app.modules.users.constants import MembershipStatus
from app.modules.users.schemas.user_schema import ProfilePublic
from app.modules.users.services.membership_service import MembershipService
from app.modules.users.services.user_service import UserService

SEND_RESET_JOB = "send_password_reset"


def _mask(email: str) -> str:
    name, _, domain = email.partition("@")
    return f"{name[0]}***@{domain}"


class AuthService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.users = UserService(session)
        self.members = MembershipService(session)
        self.tenants = TenantService(session)
        self.rbac = RbacService(session)
        self.sessions = SessionService(session)
        self.two_factor = TwoFactorService(session)
        self.links = LinkService(session)
        self.email = EmailService(session)
        self.consents = ConsentRecordRepository(session)
        self.audit = AuditService(session)

    # --- Signing in ----------------------------------------------------------------

    async def register(self, data: RegisterInput) -> ChallengePublic:
        """Create the account, its company and a trial. The emailed code proves
        that the address is theirs, so nobody is signed in before entering it."""
        async with transaction(self.session):
            user = await self.users.create(
                email=data.email,
                name=data.name,
                phone=data.phone,
                password=data.password,
            )
            get_context().actor_id = user.id
            tenant = await self.tenants.create(data.company_name, TRIAL_PLAN)
            await self.members.add_owner(user.id, OWNER_ROLE)
            await self._record_consent(user.id)
            await self.audit.record(
                "tenants.tenant.register",
                "tenant",
                tenant.id,
                after={"name": tenant.name, "slug": tenant.slug},
            )
            return await self._challenge(user.id, user.email)

    async def login(self, data: LoginInput) -> SignInResult:
        # Hashed, because the keys of the limiter are not a place for personal data.
        key = hash_token(data.identifier.strip().lower())
        await hit(f"login:{key}", *LOGIN_LIMIT)
        user = await self.users.find_by_identifier(data.identifier)
        valid = await verify_password(
            data.password, user.password_hash if user else None
        )
        if user is None or not valid or not user.is_active:
            raise InvalidCredentialsError
        # An unproven address also needs the code: it may belong to someone else.
        if user.email_verified_at is None or await self.two_factor.is_required(user.id):
            return await self._challenge(user.id, user.email)
        return await self._start_session(user.id, two_factor=False)

    async def verify_two_factor(self, data: TwoFactorVerify) -> TokenPair:
        user_id = await self.two_factor.verify(data.challenge_id, data.code)
        async with transaction(self.session):
            await self.users.mark_email_verified(user_id)
            user = await self.users.get(user_id)
            if not user.is_active:
                raise InvalidCredentialsError
            return await self._start_session(user.id, two_factor=True)

    # --- Passwords and invitations ---------------------------------------------------

    async def forgot_password(self, email: str) -> None:
        """Never says whether the account exists."""
        await hit(f"reset:{hash_token(email)}", *RESET_LIMIT)
        user = await self.users.find_by_email(email)
        if user and user.is_active and user.password_hash:
            user_id = str(user.id)
            async with transaction(self.session):
                on_commit(self.session, lambda: enqueue_job(SEND_RESET_JOB, user_id))

    async def send_password_reset(self, user_id: UUID) -> None:
        """Runs in the worker, so that the link itself never enters a queue."""
        async with transaction(self.session):
            user = await self.users.get(user_id)
            link = await self.links.create(LinkPurpose.PASSWORD_RESET, user_id)
            await self.email.send(
                "password_reset", user.email, name=user.name, link=link
            )

    async def reset_password(self, data: PasswordReset) -> None:
        """Ends every session, in case the old password was stolen."""
        async with transaction(self.session):
            link = await self.links.use(LinkPurpose.PASSWORD_RESET, data.token)
            await self.users.set_password(link.user_id, data.password)
            await self.users.mark_email_verified(link.user_id)
            await self.sessions.end_all(link.user_id)

    async def change_password(self, principal: Principal, data: PasswordChange) -> None:
        """Ends the other sessions (ADR-022)."""
        await hit(f"password:{principal.user_id}", *LOGIN_LIMIT)
        user = await self.users.get(principal.user_id)
        if not await verify_password(data.current_password, user.password_hash):
            raise InvalidCurrentPasswordError
        async with transaction(self.session):
            await self.users.set_password(user.id, data.new_password)
            await self.sessions.end_others(user.id, keep=principal.claims.session_id)
            entry = ("auth.password.change", "user", user.id)
            if tenant_id := principal.claims.tenant_id:
                await set_tenant(self.session, tenant_id)
                await self.audit.record(*entry)
            else:
                await self.audit.record_platform(*entry)

    async def accept_invite(self, data: InviteAccept) -> None:
        async with transaction(self.session):
            link = await self.links.use(LinkPurpose.INVITE, data.token)
            if link.tenant_id is None:
                raise InvalidLinkError
            user = await self.users.get(link.user_id)
            # If the address was never proven, whoever set that password may not be the
            # person who got this email. They must choose a new one.
            if user.password_hash is None or user.email_verified_at is None:
                if data.password is None:
                    raise PasswordRequiredError
                await self.users.set_password(user.id, data.password)
                await self.sessions.end_all(user.id)
            await self.users.mark_email_verified(user.id)
            get_context().actor_id = user.id
            await set_tenant(self.session, link.tenant_id)
            await self.members.activate_invited(user.id)
            await self._record_consent(user.id)

    # --- The signed-in person --------------------------------------------------------

    async def me(self, principal: Principal) -> MePublic:
        user = await self.users.get(principal.user_id)
        # Before entering the tenant, because it looks into every tenant.
        two_factor_required = await self.two_factor.is_required(user.id)
        tenants = await self._tenants_of(user.id)
        tenant_id = principal.claims.tenant_id
        permissions, modules = {}, []
        if any(t.id == tenant_id and not t.suspended for t in tenants):
            await set_tenant(self.session, tenant_id)
            membership = await self.members.find_for_user(user.id)
            permissions = (await self.rbac.get_access(membership.id)).permissions
            modules = sorted(await self.tenants.active_modules(tenant_id))
        role = await self.rbac.get_platform_role(user.id)
        return MePublic(
            user=ProfilePublic.model_validate(user),
            tenants=tenants,
            platform_permissions=sorted(self.rbac.platform_permissions(role)),
            two_factor_required=two_factor_required,
            tenant_id=tenant_id,
            permissions=permissions,
            modules=modules,
        )

    # --- Helpers -------------------------------------------------------------------

    async def _challenge(self, user_id: UUID, email: str) -> ChallengePublic:
        challenge = await self.two_factor.start(user_id)
        return ChallengePublic(
            challenge_id=challenge.id,
            email_hint=_mask(email),
            expires_at=challenge.expires_at,
        )

    async def _start_session(self, user_id: UUID, *, two_factor: bool) -> TokenPair:
        tenants = await self._tenants_of(user_id)
        # Prefer one that works. A suspended one is still chosen if it is the only one,
        # so that the person is told why they cannot continue.
        tenants.sort(key=lambda tenant: tenant.suspended)
        return await self.sessions.start(
            user_id, tenants[0].id if tenants else None, two_factor=two_factor
        )

    async def _tenants_of(self, user_id: UUID) -> list[TenantOption]:
        tenants = [
            await self.tenants.get(membership.tenant_id)
            for membership in await self.members.list_of_user(user_id)
            if membership.status is MembershipStatus.ACTIVE
        ]
        return [
            TenantOption(
                id=tenant.id,
                name=tenant.name,
                slug=tenant.slug,
                suspended=tenant.status is TenantStatus.SUSPENDED,
            )
            for tenant in tenants
        ]

    async def _record_consent(self, user_id: UUID) -> None:
        for document in ConsentDocument:
            await self.consents.add(
                ConsentRecord(
                    user_id=user_id,
                    document=document,
                    version=LEGAL_VERSION,
                    ip=get_context().ip,
                )
            )
