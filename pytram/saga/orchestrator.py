import asyncio
import logging
from typing import List, Dict

from pytram.saga.step import SagaStep
from pytram.saga.instance import SagaInstance
from pytram.persistence.memory import InMemorySagaRepository
from pytram.messaging.base import BrokerAdapter
from pytram.dispatcher import SUCCESS
from pyfaulttolerance.retry_async import retry_async

logger = logging.getLogger(__name__)

STARTED = "STARTED"
COMPLETED = "COMPLETED"
COMPENSATING = "COMPENSATING"
COMPENSATED = "COMPENSATED"
FAILED = "FAILED"
FINAL_STATES = {COMPLETED, COMPENSATED, FAILED}


class SagaOrchestrator:
    """
    Orquestrador de sagas.

    Com await_replies=True (padrão a partir da 0.3), envia um comando por vez
    e só avança quando o participante responde SUCCESS. Uma resposta FAILURE,
    ou uma falha ao publicar, dispara as compensações dos passos já concluídos,
    em ordem inversa, também uma por vez. Se uma compensação falhar, a saga
    termina em FAILED e precisa de intervenção.

    Com await_replies=False, mantém o comportamento da 0.2: publica todos os
    comandos em sequência, sem esperar respostas.
    """

    def __init__(self, name: str, steps: List[SagaStep], broker: BrokerAdapter,
                 repo: InMemorySagaRepository, await_replies: bool = True):
        self.name = name
        self.steps = steps
        self.broker = broker
        self.repo = repo
        self.await_replies = await_replies
        self.reply_queue = f"{name}.replies"
        self._listening = False
        self._done: Dict[str, asyncio.Event] = {}

    async def listen(self) -> None:
        """Inscreve o orquestrador na sua fila de respostas."""
        if not self._listening:
            await self.broker.subscribe(self.reply_queue, self.handle_reply)
            self._listening = True

    async def start(self, saga_id: str, data: dict) -> SagaInstance:
        if self.await_replies:
            await self.listen()
        instance = SagaInstance(id=saga_id, saga_name=self.name, state=STARTED,
                                step_index=0, data=dict(data), history=[])
        self._done[saga_id] = asyncio.Event()
        await self.repo.save(instance)
        await self._send_current(instance)
        return instance

    async def wait(self, saga_id: str, timeout: float | None = None) -> SagaInstance:
        """Espera a saga chegar a um estado final e devolve a instância."""
        event = self._done.setdefault(saga_id, asyncio.Event())
        await asyncio.wait_for(event.wait(), timeout)
        return await self.repo.get(saga_id)

    @retry_async(max_attempts=3, delay=0.5)
    async def _publish(self, destination: str, data: dict, **extra) -> None:
        await self.broker.publish(destination, data, **extra)

    async def _send_current(self, instance: SagaInstance) -> None:
        while instance.step_index < len(self.steps):
            step = self.steps[instance.step_index]
            try:
                extra = {"saga_id": instance.id, "reply_to": self.reply_queue} if self.await_replies else {}
                await self._publish(step.command, instance.data, **extra)
            except Exception as e:
                logger.error("Erro ao publicar %s: %s", step.command, e)
                await self._fail(instance, f"{step.command}: {e}")
                return
            instance.history.append(f"sent:{step.command}")
            await self.repo.update(instance)
            if self.await_replies:
                return  # o próximo passo depende da resposta
            instance.step_index += 1
        await self._finish(instance, COMPLETED)

    async def handle_reply(self, message: dict) -> None:
        instance = await self.repo.get(message.get("saga_id"))
        if instance is None:
            return  # resposta de uma saga desconhecida
        ok = message.get("outcome") == SUCCESS
        error = (message.get("payload") or {}).get("error", "falha")

        if instance.state == STARTED:
            step = self.steps[instance.step_index]
            if message.get("command") != step.command:
                return  # resposta atrasada ou de outro passo
            if ok:
                instance.history.append(f"ok:{step.command}")
                instance.data.update(message.get("payload") or {})
                instance.step_index += 1
                await self.repo.update(instance)
                await self._send_current(instance)
            else:
                instance.history.append(f"fail:{step.command}")
                await self._fail(instance, f"{step.command}: {error}")

        elif instance.state == COMPENSATING:
            step = self.steps[instance.comp_index]
            if message.get("command") != step.compensation:
                return
            if ok:
                instance.history.append(f"compensated:{step.compensation}")
                instance.comp_index -= 1
                await self.repo.update(instance)
                await self._send_compensation(instance)
            else:
                # compensação falhou: exige intervenção (ou nova tentativa)
                instance.error = f"{instance.error}; compensação {step.compensation}: {error}"
                await self._finish(instance, FAILED)

    async def _fail(self, instance: SagaInstance, error: str) -> None:
        """Inicia as compensações dos passos já concluídos, em ordem inversa."""
        instance.error = error
        instance.state = COMPENSATING
        instance.comp_index = instance.step_index - 1
        await self.repo.update(instance)
        await self._send_compensation(instance)

    async def _send_compensation(self, instance: SagaInstance) -> None:
        while instance.comp_index >= 0:
            step = self.steps[instance.comp_index]
            if not step.compensation:
                instance.comp_index -= 1
                continue
            try:
                extra = {"saga_id": instance.id, "reply_to": self.reply_queue} if self.await_replies else {}
                await self._publish(step.compensation, instance.data, **extra)
            except Exception as e:
                logger.error("Erro ao compensar a saga %s: %s", instance.id, e)
                instance.error = f"{instance.error}; compensação {step.compensation}: {e}"
                await self._finish(instance, FAILED)
                return
            instance.history.append(f"sent:{step.compensation}")
            await self.repo.update(instance)
            if self.await_replies:
                return  # a próxima compensação depende da resposta
            instance.comp_index -= 1
        await self._finish(instance, COMPENSATED)

    async def _finish(self, instance: SagaInstance, state: str) -> None:
        instance.state = state
        await self.repo.update(instance)
        self._done.setdefault(instance.id, asyncio.Event()).set()
