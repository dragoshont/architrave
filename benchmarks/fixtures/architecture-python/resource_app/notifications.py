from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from .events import ResourceCreated
from .store import Store


class DeliveryFailure(RuntimeError):
    pass


class Dispatcher:
    def __init__(self, store: Store, deliver: Callable[[ResourceCreated], None]):
        self.store = store
        self.deliver = deliver

    def drain(self) -> list[str]:
        errors = []
        with ThreadPoolExecutor(max_workers=1) as executor:
            for resource_id, event in self.store.pending():
                future = executor.submit(self.deliver, event)
                try:
                    future.result()
                except DeliveryFailure as error:
                    errors.append(str(error))
                    self.store.record_attempt(resource_id, str(error))
                else:
                    self.store.record_attempt(resource_id, None)
        return errors
