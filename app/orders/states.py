# app/orders/states.py
from abc import ABC, abstractmethod
from typing import Dict, List, Type


class AbstractOrderState(ABC):
    @abstractmethod
    def allowed_transitions(self) -> List[str]:
        pass

    def validate_transition(self, next_status: str) -> None:
        if next_status.lower() not in self.allowed_transitions():
            raise ValueError(
                f"Invalid transition to '{next_status}'. Allowed: {self.allowed_transitions()}"
            )

    def ensure_cancellable(self) -> None:
        if "cancelled" not in self.allowed_transitions():
            raise ValueError(f"Order cannot be cancelled in its current state.")


class OrderStateFactory:
    _registry: Dict[str, Type[AbstractOrderState]] = {}

    @classmethod
    def register(cls, status_name: str):
        def decorator(state_cls: Type[AbstractOrderState]):
            cls._registry[status_name.lower()] = state_cls
            return state_cls
        return decorator

    @classmethod
    def get_state(cls, status_name: str) -> AbstractOrderState:
        state_cls = cls._registry.get(status_name.lower())
        if not state_cls:
            raise ValueError(f"Unknown order state: '{status_name}'.")
        return state_cls()


@OrderStateFactory.register("pending")
@OrderStateFactory.register("processing")
class ProcessingState(AbstractOrderState):
    def allowed_transitions(self) -> List[str]:
        return ["shipped", "cancelled"]


@OrderStateFactory.register("shipped")
class ShippedState(AbstractOrderState):
    def allowed_transitions(self) -> List[str]:
        return ["delivered"]


@OrderStateFactory.register("delivered")
class DeliveredState(AbstractOrderState):
    def allowed_transitions(self) -> List[str]:
        return []


@OrderStateFactory.register("cancelled")
class CancelledState(AbstractOrderState):
    def allowed_transitions(self) -> List[str]:
        return []
