# app/notifications/decorators.py
from abc import ABC, abstractmethod


class AbstractNotifier(ABC):
    @abstractmethod
    async def send(self, recipient: str, message: str) -> None:
        pass


class BaseNotifier(AbstractNotifier):
    """Empty core notifier so Email, SMS, and WhatsApp are all Decorators."""
    async def send(self, recipient: str, message: str) -> None:
        pass


class NotifierDecorator(AbstractNotifier):
    def __init__(self, wrapped: AbstractNotifier):
        self._wrapped = wrapped

    async def send(self, recipient: str, message: str) -> None:
        await self._wrapped.send(recipient, message)


class EmailNotifierDecorator(NotifierDecorator):
    async def send(self, recipient: str, message: str) -> None:
        await super().send(recipient, message)
        print(f"📧 [EMAIL] To: {recipient}\n{message}\n")


class SMSNotifierDecorator(NotifierDecorator):
    async def send(self, recipient: str, message: str) -> None:
        await super().send(recipient, message)
        print(f"📱 [SMS] To: {recipient}\n{message}\n")


class WhatsAppNotifierDecorator(NotifierDecorator):
    async def send(self, recipient: str, message: str) -> None:
        await super().send(recipient, message)
        print(f"💬 [WHATSAPP] To: {recipient}\n{message}\n")
