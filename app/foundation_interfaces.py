"""Minimal provider/executor contracts; no speculative integrations."""
from typing import Protocol, Callable

class Provider(Protocol):
    async def complete(self, history:list, prompt:str, model:str, *, stopped:Callable, on_delta:Callable)->str: ...

class Executor(Protocol):
    def run(self, source:str, *, approved:bool, stopped:Callable, timeout:float)->dict: ...
