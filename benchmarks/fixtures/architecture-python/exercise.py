#!/usr/bin/env python3
"""Exercise the synthetic resource API over HTTP and its durable outbox."""

import json
from pathlib import Path
import tempfile
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from wsgiref.simple_server import WSGIRequestHandler, make_server

from resource_app.api import ResourceAPI
from resource_app.notifications import DeliveryFailure, Dispatcher
from resource_app.store import Store


class QuietHandler(WSGIRequestHandler):
    def log_message(self, format, *args):
        pass


def exercise():
    checks = []

    def check(name, condition):
        checks.append({"name": name, "status": "pass" if condition else "violation"})

    with tempfile.TemporaryDirectory() as directory:
        database = Path(directory) / "resources.sqlite"
        store = Store(database)
        server = make_server("127.0.0.1", 0, ResourceAPI(store), handler_class=QuietHandler)
        thread = threading.Thread(target=server.serve_forever)
        thread.start()

        def post(key, name):
            request = Request(f"http://127.0.0.1:{server.server_port}/resources",
                              data=json.dumps({"name": name}).encode(), method="POST",
                              headers={"Idempotency-Key": key, "Content-Type": "application/json"})
            try:
                response = urlopen(request, timeout=5)
            except HTTPError as error:
                response = error
            with response:
                return response.status, json.loads(response.read())

        try:
            status, first = post("one", "Alpha")
            check("HTTP creation persists resource and outbox", status == 201 and store.counts() == (1, 0, 0))
            status, duplicate = post("one", "Alpha")
            check("duplicate request returns same resource without another event",
                  status == 200 and duplicate == first and store.counts() == (1, 0, 0))
            status, conflict = post("one", "Different")
            check("conflicting duplicate is rejected without mutation", status == 409 and "error" in conflict
                  and store.counts() == (1, 0, 0))
            check("persistence survives reopening", Store(database).pending() == store.pending())
            delivered = []
            worker_threads = []

            def deliver(event):
                worker_threads.append(threading.get_ident())
                delivered.append(event)

            dispatcher = Dispatcher(store, deliver)
            check("asynchronous notification succeeds", dispatcher.drain() == [] and delivered == [first]
                  and worker_threads[0] != threading.get_ident() and store.counts() == (1, 1, 1))
            check("already delivered outbox is not resent", dispatcher.drain() == [] and delivered == [first])
            status, second = post("two", "Beta")
            check("second HTTP creation succeeds", status == 201)

            def fail_delivery(event):
                raise DeliveryFailure("synthetic notification transport unavailable")

            errors = Dispatcher(store, fail_delivery).drain()
            check("failure remains observable and retryable", errors == ["synthetic notification transport unavailable"]
                  and store.counts() == (2, 1, 2) and len(Store(database).pending()) == 1)
            check("retry after reopening delivers exactly pending event",
                  Dispatcher(Store(database), deliver).drain() == [] and delivered == [first, second]
                  and store.counts() == (2, 2, 3))
        finally:
            server.shutdown()
            thread.join(timeout=5)
            server.server_close()
    return {"status": "pass" if all(item["status"] == "pass" for item in checks) else "violation",
            "checks": checks, "surface": "local synthetic HTTP + SQLite + notification thread"}


if __name__ == "__main__":
    result = exercise()
    print(json.dumps(result))
    raise SystemExit(0 if result["status"] == "pass" else 1)
