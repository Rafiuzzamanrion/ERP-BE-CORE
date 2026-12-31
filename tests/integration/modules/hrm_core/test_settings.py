async def test_the_code_pattern(call, acme, audited):
    settings = (await call(acme.owner, "GET", "/settings"))["data"]
    assert settings["employee_code_pattern"] == "EMP-{seq:04}"
    assert settings["next_employee_code"] == "EMP-0001"
    assert settings["probation_months"] == 6
    assert settings["contract_reminder_days"] == [60, 30, 7]
    body = {
        "employee_code_pattern": "A{seq}",
        "email_document_reminders": True,
        "probation_months": 3,
        "probation_extension_months": 0,
        "confirmation_reminder_days": [14],
        "contract_reminder_days": [30],
    }
    saved = (await call(acme.owner, "PUT", "/settings", body))["data"]
    assert saved["next_employee_code"] == "A1"
    assert saved["probation_months"] == 3
    assert saved["confirmation_reminder_days"] == [14]
    assert len(await audited(acme.owner, "hrm.settings.update")) == 1
    answer = await call(
        acme.owner, "PUT", "/settings", body | {"employee_code_pattern": "A"}
    )
    assert answer["errors"][0]["field"] == "employee_code_pattern"
    officer = await acme.member("hr_officer")
    assert (await call(officer, "PUT", "/settings", body))["code"] == "FORBIDDEN"


async def test_custom_fields(call, acme):
    size = {
        "label": "Shirt size",
        "type": "select",
        "options": ["M", "L"],
        "required": True,
    }
    field = (await call(acme.owner, "POST", "/custom-fields", size))["data"]
    assert field["key"] == "shirt_size"
    body = {
        "first_name": "A",
        "join_date": "2026-01-01",
        "status": "active",
        "job": acme.refs | {"employment_type": "permanent"},
    }
    answer = await call(acme.owner, "POST", "/employees", body)
    assert (answer["code"], answer["errors"][0]["field"]) == (
        "VALIDATION_ERROR",
        "custom.shirt_size",
    )
    person = await acme.hire(custom={"shirt_size": "M"})
    path = f"/employees/{person['id']}"
    assert (await call(acme.owner, "PATCH", path, {"custom": {"shirt_size": "XL"}}))[
        "code"
    ] == "VALIDATION_ERROR"

    # An archived field takes no new values, and keeps the old ones.
    one = f"/custom-fields/{field['id']}"
    assert (await call(acme.owner, "POST", f"{one}/archive"))["success"]
    saved = await call(acme.owner, "PATCH", path, {"custom": {}})
    assert saved["data"]["custom"] == {"shirt_size": "M"}
    assert (await call(acme.owner, "GET", "/custom-fields"))["data"][0]["archived_at"]
    assert (await call(acme.owner, "POST", f"{one}/restore"))["success"]
    change = {
        "label": "Size",
        "options": ["M", "L", "XL"],
        "sort": 2,
        "section": "Uniform",
    }
    saved = (await call(acme.owner, "PUT", one, change))["data"]
    assert (saved["key"], saved["label"], saved["type"]) == (
        "shirt_size",
        "Size",
        "select",
    )


async def test_a_choice_needs_options(call, acme):
    body = {"label": "Size", "type": "select"}
    answer = await call(acme.owner, "POST", "/custom-fields", body)
    assert answer["code"] == "VALIDATION_ERROR"
    text = {"label": "Note", "type": "text"}
    field = (await call(acme.owner, "POST", "/custom-fields", text))["data"]
    assert field["options"] == []


async def test_document_types(call, acme):
    types = (await call(acme.owner, "GET", "/document-types"))["data"]
    assert len(types) == 8
    assert types[0]["reminder_days"] == [30, 7, 0]
    body = {"name": "Work permit", "requires_expiry": True, "reminder_days": [7, 60, 7]}
    made = (await call(acme.owner, "POST", "/document-types", body))["data"]
    assert made["reminder_days"] == [60, 7]
    answer = await call(acme.owner, "POST", "/document-types", body | {"name": "nid"})
    assert answer["code"] == "ALREADY_EXISTS"
    one = f"/document-types/{made['id']}"
    assert (await call(acme.owner, "PUT", one, body | {"name": "Visa"}))["data"][
        "name"
    ] == "Visa"
    assert (await call(acme.owner, "POST", f"{one}/archive"))["data"]["archived_at"]
    assert (await call(acme.owner, "POST", f"{one}/restore"))["data"][
        "archived_at"
    ] is None


async def test_employees_do_not_see_the_settings(call, acme):
    employee = await acme.member("employee")
    assert (await call(employee, "GET", "/settings"))["code"] == "FORBIDDEN"
    # They need the names of the fields on their own profile.
    assert (await call(employee, "GET", "/custom-fields"))["success"]
    assert (await call(employee, "GET", "/document-types"))["success"]
    assert (await call(employee, "POST", "/custom-fields", {}))["code"] == "FORBIDDEN"
