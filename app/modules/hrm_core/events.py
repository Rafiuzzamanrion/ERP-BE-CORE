"""Events of this module. Payloads hold ids and names of fields, never values."""

EMPLOYEE_CREATED = "hrm.employee.created"  # {"employee_id": str}
EMPLOYEE_UPDATED = "hrm.employee.updated"  # {"employee_id": str, "fields": [str]}
# Also {"job_id": str, "effective_from": str}. The date may be in the future.
EMPLOYEE_JOB_CHANGED = "hrm.employee.job_changed"
# {"employee_id": str, "action_id": str, "type": str, "job_id": str}
LIFECYCLE_APPLIED = "hrm.lifecycle.applied"
