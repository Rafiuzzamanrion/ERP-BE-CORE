from app.core.permissions import PermissionDef

AUDIT_READ = "audit.log.read"

PERMISSIONS = [PermissionDef(AUDIT_READ, "Read the audit log")]

# A field is secret when one of the words in its name is: password_hash, owner_nid.
SECRET_WORDS = frozenset(
    {
        "password",
        "token",
        "secret",
        "hash",
        "otp",
        "nid",
        "tin",
        "passport",
        "account",
    }
)
