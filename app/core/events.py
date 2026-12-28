# app/core/events.py
from typing import Callable, Dict, List, Any, Awaitable
from collections import defaultdict

EventHandler = Callable[[Dict[str, Any]], Awaitable[None]]


class EventBus:
    def __init__(self):
        self._subscribers: Dict[str, List[EventHandler]] = defaultdict(list)

    def subscribe(self, event_name: str, handler: EventHandler) -> None:
        if handler not in self._subscribers[event_name]:
            self._subscribers[event_name].append(handler)

    async def publish(self, event_name: str, payload: Dict[str, Any]) -> None:
        for handler in self._subscribers.get(event_name, []):
            await handler(payload)


event_bus = EventBus()
