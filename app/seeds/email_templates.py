def _page(body: str) -> str:
    return (
        '<div style="font-family:sans-serif;max-width:480px;margin:auto">'
        f"{body}<p>ERP-SoftQare</p></div>"
    )


EMAIL_TEMPLATES: dict[str, dict[str, str]] = {
    "two_factor_code": {
        "subject": "{{ code }} is your sign-in code",
        "html": _page(
            "<p>Hello {{ name }},</p><p>Your sign-in code is</p>"
            '<p style="font-size:28px;letter-spacing:6px"><b>{{ code }}</b></p>'
            "<p>It works for {{ minutes }} minutes. If you did not try to sign in, "
            "change your password.</p>"
        ),
        "text": (
            "Hello {{ name }},\n\nYour sign-in code is {{ code }}.\n"
            "It works for {{ minutes }} minutes. If you did not try to sign in, "
            "change your password.\n"
        ),
    },
    "password_reset": {
        "subject": "Reset your password",
        "html": _page(
            "<p>Hello {{ name }},</p>"
            '<p><a href="{{ link }}">Choose a new password</a></p>'
            "<p>The link works once, for one hour. If you did not ask for it, "
            "you can ignore this email.</p>"
        ),
        "text": (
            "Hello {{ name }},\n\nChoose a new password:\n{{ link }}\n\n"
            "The link works once, for one hour. If you did not ask for it, "
            "you can ignore this email.\n"
        ),
    },
    "user_invited": {
        "subject": "Join {{ company }} on ERP-SoftQare",
        "html": _page(
            "<p>Hello {{ name }},</p><p>{{ company }} invites you to ERP-SoftQare.</p>"
            '<p><a href="{{ link }}">Accept the invitation</a></p>'
            "<p>The link works for 7 days.</p>"
        ),
        "text": (
            "Hello {{ name }},\n\n{{ company }} invites you to ERP-SoftQare.\n"
            "Accept the invitation:\n{{ link }}\n\nThe link works for 7 days.\n"
        ),
    },
    "hrm_document_expiring": {
        "subject": "{{ title }}",
        "html": _page(
            "<p>Hello {{ name }},</p><p><b>{{ title }}</b></p><p>{{ body }}</p>"
            '<p><a href="{{ link }}">Open the documents</a></p>'
        ),
        "text": ("Hello {{ name }},\n\n{{ title }}\n\n{{ body }}\n\n{{ link }}\n"),
    },
    "notification": {
        "subject": "{{ title }}",
        "html": _page(
            "<p>Hello {{ name }},</p><p><b>{{ title }}</b></p>"
            '<p><a href="{{ link }}">Open ERP-SoftQare</a></p>'
        ),
        "text": "Hello {{ name }},\n\n{{ title }}\n\n{{ link }}\n",
    },
    "platform_alert": {
        "subject": "ERP-SoftQare: {{ title }}",
        "html": _page(
            "<p>Hello {{ name }},</p><p><b>{{ title }}</b></p><p>{{ body }}</p>"
            '<p><a href="{{ link }}">Open ERP-SoftQare</a></p>'
        ),
        "text": ("Hello {{ name }},\n\n{{ title }}\n\n{{ body }}\n\n{{ link }}\n"),
    },
}
