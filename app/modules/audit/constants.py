from app.core.permissions import PermissionDef

AUDIT_READ = "audit.log.read"
AUDIT_EXPORT = "audit.log.export"

PERMISSIONS = [
    PermissionDef(AUDIT_READ, "Read the audit log"),
    PermissionDef(AUDIT_EXPORT, "Download the audit log as an Excel file"),
]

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
        "bin",
        "passport",
        "account",
    }
)
