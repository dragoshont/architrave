import json

from .store import DuplicateConflict, Store


class ResourceAPI:
    def __init__(self, store: Store):
        self.store = store

    def post(self, request_key: str, name: str):
        if not request_key or not isinstance(name, str) or not name.strip():
            return 400, {"error": "a request key and non-empty resource name are required"}
        try:
            resource, created = self.store.create(request_key, name)
        except DuplicateConflict as error:
            return 409, {"error": str(error)}
        return (201 if created else 200), resource

    def __call__(self, environ, start_response):
        if environ["REQUEST_METHOD"] != "POST" or environ["PATH_INFO"] != "/resources":
            status, result = 404, {"error": "unknown resource endpoint"}
        else:
            try:
                size = int(environ.get("CONTENT_LENGTH") or "0")
                payload = json.loads(environ["wsgi.input"].read(size))
                if not isinstance(payload, dict):
                    raise ValueError("resource body must be an object")
                status, result = self.post(environ.get("HTTP_IDEMPOTENCY_KEY", ""), payload.get("name"))
            except (ValueError, UnicodeDecodeError) as error:
                status, result = 400, {"error": str(error)}
        reasons = {200: "OK", 201: "Created", 400: "Bad Request", 404: "Not Found", 409: "Conflict"}
        body = json.dumps(result).encode()
        start_response(f"{status} {reasons[status]}", [("Content-Type", "application/json"),
                                                      ("Content-Length", str(len(body)))])
        return [body]
