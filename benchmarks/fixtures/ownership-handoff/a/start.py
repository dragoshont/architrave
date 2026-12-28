from .plugins import load
from .config import CONFIG


def start():
    return load()
