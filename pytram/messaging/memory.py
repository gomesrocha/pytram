import asyncio
import logging
from collections import defaultdict
from typing import Callable, Any, Dict, List
from .base import BrokerAdapter

logger = logging.getLogger(__name__)


class InMemoryBroker(BrokerAdapter):
    """
    Broker em memória, assíncrono, para testes e exemplos locais.
    Cada envelope é entregue em uma tarefa separada, como num broker real:
    quem publica não recebe as exceções de quem consome.
    """

    def __init__(self):
        self._subscribers: Dict[str, List[Callable[[dict], Any]]] = defaultdict(list)
        self._tasks: set = set()
        self.sent: List[tuple] = []

    async def connect(self) -> None:
        return None

    async def send(self, destination: str, envelope: dict) -> None:
        self.sent.append((destination, envelope))
        for handler in list(self._subscribers.get(destination, [])):
            task = asyncio.create_task(self._deliver(handler, envelope))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    async def _deliver(self, handler, envelope):
        try:
            await handler(envelope)
        except Exception:
            logger.exception("Falha no consumidor de %s", envelope.get("type"))

    async def subscribe(self, queue: str, handler: Callable[[dict], Any]) -> None:
        self._subscribers[queue].append(handler)

    async def drain(self) -> None:
        """Aguarda até não restar nenhuma entrega pendente."""
        while True:
            await asyncio.sleep(0)
            pending = [t for t in self._tasks if not t.done()]
            if not pending:
                return
            await asyncio.gather(*pending, return_exceptions=True)
