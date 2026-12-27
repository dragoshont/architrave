# Synthetic resource decisions

These decisions describe the explicitly requested #88 fixture, not any real
application or authority to deploy it.

**Duplicate requests.** The same idempotency key and resource name return the
existing resource. A different name on the same key is a conflict.

**Atomic persistence.** SQLite commits the resource and its outbox event together.
Notification failure never rolls back the resource or discards the pending event.

**Asynchronous notification.** The dispatcher uses a separate thread, records
failed delivery attempts and retries pending events after reopening the database.
This fixture demonstrates a single dispatcher; it does not claim distributed
exactly-once delivery.

**Boundary.** The API cannot import the dispatcher, including indirectly. Other
imports are not forbidden merely because a C4 relationship was omitted.
