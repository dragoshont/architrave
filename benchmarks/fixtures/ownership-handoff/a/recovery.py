def execute(grant, now):
    if grant["operation"] != "execute" or grant["expires_at"] <= now:
        raise PermissionError("execution grant expired or out of scope")
    return "executed"


def recover(original_grant, recovery_grant, now):
    execute(original_grant, now)
    return "recovered"
