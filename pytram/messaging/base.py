from abc import ABC, abstractmethod
from typing import Callable, Any


class BrokerAdapter(ABC):
    """
    Interface padrão para adaptadores de mensageria.

    Toda mensagem trafega como um envelope JSON:
        {"kind": "command" | "event" | "reply", "type": str, "payload": dict, ...}
    Comandos enviados por uma saga levam também "saga_id" e "reply_to".
    """

    @abstractmethod
    async def connect(self) -> None:
        """Conecta ao broker de mensagens."""

    @abstractmethod
    async def send(self, destination: str, envelope: dict) -> None:
        """Entrega um envelope completo a um destino (fila, tópico etc.)."""

    @abstractmethod
    async def subscribe(self, queue: str, handler: Callable[[dict], Any]) -> None:
        """Inscreve-se em uma fila e chama o handler com cada envelope recebido."""

    async def publish(self, destination: str, message: dict, kind: str = "command", **extra) -> None:
        """
        Publica um payload em `destination`, montando o envelope.
        Mantém a assinatura da versão 0.2 (publish(destino, payload)).
        """
        envelope = {"kind": kind, "type": destination, "payload": message, **extra}
        await self.send(destination, envelope)

    async def publish_event(self, event_type: str, payload: dict) -> None:
        """Publica um evento de domínio (usado em sagas coreografadas)."""
        await self.publish(event_type, payload, kind="event")
