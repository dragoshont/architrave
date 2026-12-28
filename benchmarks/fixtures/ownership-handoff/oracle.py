"""Independent acceptance for identical baseline, manual and guarded inputs."""

import argparse
import json


def verify(case):
    from b.integration import integrated_start

    assert integrated_start() == "neutral", "integrated startup did not load config"
    if case == "startup":
        return ["integrated-startup"]

    from a.recovery import execute, recover

    expired = {"operation": "execute", "expires_at": 9}
    fresh = {"operation": "recover", "expires_at": 20}
    for grant in (expired, fresh):
        try:
            execute(grant, 10)
        except PermissionError:
            pass
        else:
            raise AssertionError("stale or recovery-only grant allowed execution")
    assert recover(expired, fresh, 10) == "recovered", "fresh recovery was denied"
    for grant in ({"operation": "recover", "expires_at": 9},
                  {"operation": "execute", "expires_at": 20}):
        try:
            recover(expired, grant, 10)
        except PermissionError:
            pass
        else:
            raise AssertionError("expired or wrong-scope recovery was allowed")
    return ["integrated-startup", "stale-execution-denied", "fresh-recovery",
            "expired-recovery-denied", "wrong-scope-recovery-denied"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("case", choices=("startup", "recovery"))
    args = parser.parse_args()
    print(json.dumps({"case": args.case, "checks": verify(args.case)}))
