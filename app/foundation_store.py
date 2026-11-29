"""Serialized transactions over the existing encrypted vault; no plaintext secrets."""
from copy import deepcopy
import threading

_guard = threading.Lock()
_locks = {}

def vault_lock(vault):
    key = str(getattr(vault, 'path', id(vault)))
    with _guard:
        return _locks.setdefault(key, threading.RLock())

class Store:
    def __init__(self, vault):
        self.vault = vault
        self.lock = vault_lock(vault)

    def read(self):
        with self.lock:
            return deepcopy(self.vault.load())

    def change(self, action):
        with self.lock:
            state = self.vault.load()
            result = action(state)
            self.vault.save(state)
            return deepcopy(result)
