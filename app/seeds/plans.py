from app.modules.tenants.constants import TRIAL_PLAN

# Prices and the length of the trial are open questions in docs/PLAN.md.
PLANS: list[dict] = [
    {
        "code": TRIAL_PLAN,
        "name": "Trial",
        "period_days": 14,
        "module_codes": ["hrm"],
    },
    {
        "code": "standard",
        "name": "Standard",
        "period_days": 30,
        "module_codes": ["hrm"],
    },
]
