# app/orders/states.py
from abc import ABC, abstractmethod
from typing import Dict, Type


class AbstractOrderState(ABC):
    @abstractmethod
    def ensure_cancellable(self) -> None:
        """Raises ValueError if the order cannot be cancelled in this state."""
        pass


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


@OrderStateFactory.register("processing")
@OrderStateFactory.register("pending")
class CancellableState(AbstractOrderState):
    def ensure_cancellable(self) -> None:
        pass  # Allowed!


@OrderStateFactory.register("shipped")
class ShippedState(AbstractOrderState):
    def ensure_cancellable(self) -> None:
        raise ValueError("Cannot cancel order. It has already been marked as 'Shipped'.")


@OrderStateFactory.register("delivered")
class DeliveredState(AbstractOrderState):
    def ensure_cancellable(self) -> None:
        raise ValueError("Cannot cancel order. It has already been marked as 'Delivered'.")


@OrderStateFactory.register("cancelled")
class CancelledState(AbstractOrderState):
    def ensure_cancellable(self) -> None:
        raise ValueError("Order is already cancelled.")
