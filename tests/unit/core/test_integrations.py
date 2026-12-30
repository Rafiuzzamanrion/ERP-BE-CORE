from urllib.parse import unquote

import pytest

from app.core.config import settings
from app.integrations import ai, payments, sms
from app.integrations.email import EmailMessage, get_email_sender
from app.integrations.storage import b2, cloudinary

MESSAGE = EmailMessage(to="a@b.com", subject="Hi", html="<b>Hi</b>", text="Hi")


async def test_console_email():
    await get_email_sender().send(MESSAGE)


async def test_smtp_email(monkeypatch):
    sent = []

    class FakeSmtp:
        def __init__(self, host, port, timeout):
            self.address = (host, port)

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def send_message(self, mime):
            sent.append((self.address, mime))

    monkeypatch.setattr(settings, "EMAIL_PROVIDER", "smtp")
    monkeypatch.setattr("smtplib.SMTP", FakeSmtp)
    await get_email_sender().send(MESSAGE)
    address, mime = sent[0]
    assert address == (settings.SMTP_HOST, settings.SMTP_PORT)
    assert mime["To"] == "a@b.com"
    assert mime.get_body(("plain",)).get_content().strip() == "Hi"
    assert mime.get_body(("html",)).get_content().strip() == "<b>Hi</b>"


async def test_resend_email(monkeypatch):
    sent = []
    monkeypatch.setattr(settings, "EMAIL_PROVIDER", "resend")
    monkeypatch.setattr("resend.Emails.send", sent.append)
    await get_email_sender().send(MESSAGE)
    assert sent[0]["to"] == ["a@b.com"]


async def test_images(monkeypatch):
    calls = []

    def upload(content, **options):
        calls.append((content, options["folder"]))
        return {"secure_url": "https://x/y.jpg", "public_id": "y"}

    monkeypatch.setattr("cloudinary.uploader.upload", upload)
    monkeypatch.setattr("cloudinary.uploader.destroy", calls.append)
    image = await cloudinary.upload_image(b"x", "erp/photos")
    await cloudinary.delete_image(image.public_id)
    assert image.url == "https://x/y.jpg"
    assert calls == [(b"x", "erp/photos"), "y"]


async def test_files(monkeypatch):
    calls = []

    class FakeS3:
        def put_object(self, **options):
            calls.append(("put", options["Key"], options["ContentType"]))

        def delete_object(self, **options):
            calls.append(("delete", options["Key"]))

    with monkeypatch.context() as patch:
        patch.setattr(b2, "_client", FakeS3)
        await b2.upload_file("a/b.pdf", b"x", "application/pdf")
        await b2.delete_file("a/b.pdf")
    assert calls == [("put", "a/b.pdf", "application/pdf"), ("delete", "a/b.pdf")]
    url = b2.signed_url("a/b.pdf")
    assert url.startswith(f"{settings.S3_ENDPOINT_URL}/{settings.S3_BUCKET}/a/b.pdf?")
    assert f"X-Amz-Expires={b2.SIGNED_URL_SECONDS}" in url


def test_a_signed_link_says_how_to_open_the_file():
    url = unquote(b2.signed_url("a/b", "পরিচয়পত্র.pdf", "application/pdf"))
    assert "response-content-type=application/pdf" in url
    assert "response-content-disposition=inline; filename*=UTF-8''" in url
    url = unquote(b2.signed_url("a/b", "b.pdf", "application/pdf", is_download=True))
    assert "attachment; filename*=UTF-8''b.pdf" in url


async def test_sms_and_ai_are_only_stand_ins():
    await sms.get_sms_provider().send("+8801712345678", "Hi")
    assert (await ai.get_ai_provider().complete("Hello")).startswith("[mock]")


def test_payment_gateways_are_registered_by_name(monkeypatch):
    monkeypatch.setattr(payments, "_gateways", {})
    with pytest.raises(LookupError, match="sslcommerz"):
        payments.get_gateway("sslcommerz")
    gateway = object()
    payments.register_gateway("sslcommerz", gateway)
    assert payments.get_gateway("sslcommerz") is gateway
