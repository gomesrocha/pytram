import asyncio
import pytest

from pytram.dispatcher import make_dispatcher
from pytram.messaging.memory import InMemoryBroker
from pytram.persistence.memory import InMemorySagaRepository
from pytram.registry import command as cmdreg, event as evreg
from pytram.registry.command import command_handler
from pytram.registry.event import event_handler
from pytram.saga.orchestrator import SagaOrchestrator, COMPLETED, COMPENSATED, FAILED
from pytram.saga.step import SagaStep


@pytest.fixture(autouse=True)
def clean_registry():
    cmdreg._command_registry.clear()
    evreg._event_registry.clear()


def run(coro):
    return asyncio.run(coro)


async def build(steps, fail_on=None, log=None):
    log = log if log is not None else []
    broker = InMemoryBroker()

    def make(name, fails=False):
        async def h(data):
            log.append(name)
            if fails:
                raise RuntimeError(f"{name} falhou")
            return {f"{name}_ok": True}
        return h

    names = {s.command for s in steps} | {s.compensation for s in steps if s.compensation}
    dispatch = make_dispatcher(broker)
    for n in names:
        command_handler(n)(make(n, fails=(n == fail_on)))
        await broker.subscribe(n, dispatch)
    saga = SagaOrchestrator("CompraSaga", steps, broker, InMemorySagaRepository())
    return broker, saga, log


STEPS = [
    SagaStep("CriarPedido", "CancelarPedido"),
    SagaStep("CobrarPagamento", "EstornarPagamento"),
    SagaStep("ReservarEstoque"),
]


def test_saga_completa_envia_um_comando_por_vez_e_acumula_dados():
    async def go():
        broker, saga, log = await build(STEPS)
        await saga.start("s1", {"pedido": 42})
        inst = await saga.wait("s1", timeout=2)
        assert inst.state == COMPLETED
        assert log == ["CriarPedido", "CobrarPagamento", "ReservarEstoque"]
        assert inst.data["CobrarPagamento_ok"] is True
    run(go())


def test_falha_de_negocio_compensa_em_ordem_inversa():
    async def go():
        broker, saga, log = await build(STEPS, fail_on="ReservarEstoque")
        await saga.start("s1", {"pedido": 42})
        inst = await saga.wait("s1", timeout=2)
        await broker.drain()
        assert inst.state == COMPENSATED
        assert log == ["CriarPedido", "CobrarPagamento", "ReservarEstoque",
                       "EstornarPagamento", "CancelarPedido"]
        assert "estoque" in inst.error.lower() or "ReservarEstoque" in inst.error
    run(go())


def test_falha_no_primeiro_passo_nao_compensa_nada():
    async def go():
        broker, saga, log = await build(STEPS, fail_on="CriarPedido")
        await saga.start("s1", {})
        inst = await saga.wait("s1", timeout=2)
        await broker.drain()
        assert inst.state == COMPENSATED
        assert log == ["CriarPedido"]
    run(go())


def test_falha_ao_publicar_compensa_passos_concluidos():
    class Quebrado(InMemoryBroker):
        async def send(self, destination, envelope):
            if destination == "ReservarEstoque":
                raise ConnectionError("fila indisponível")
            await super().send(destination, envelope)

    async def go():
        broker = Quebrado()
        log = []
        dispatch = make_dispatcher(broker)
        for n in ["CriarPedido", "CobrarPagamento", "EstornarPagamento", "CancelarPedido"]:
            async def h(data, n=n):
                log.append(n)
            command_handler(n)(h)
            await broker.subscribe(n, dispatch)
        saga = SagaOrchestrator("CompraSaga", STEPS, broker, InMemorySagaRepository())
        saga._publish.__wrapped__  # retry presente
        await saga.start("s1", {})
        inst = await saga.wait("s1", timeout=5)
        await broker.drain()
        assert inst.state == COMPENSATED
        assert log == ["CriarPedido", "CobrarPagamento", "EstornarPagamento", "CancelarPedido"]
    run(go())


def test_modo_legado_sem_respostas():
    async def go():
        broker, _, log = await build(STEPS)
        saga = SagaOrchestrator("Legado", STEPS, broker, InMemorySagaRepository(), await_replies=False)
        await saga.start("s1", {})
        inst = await saga.wait("s1", timeout=2)
        await broker.drain()
        assert inst.state == COMPLETED
        assert sorted(log) == sorted(["CriarPedido", "CobrarPagamento", "ReservarEstoque"])
    run(go())


def test_coreografia_com_eventos():
    async def go():
        broker = InMemoryBroker()
        log = []

        @event_handler("PedidoCriado")
        async def pagamento(d):
            log.append("cobrar"); await broker.publish_event("PagamentoAprovado", d)

        @event_handler("PagamentoAprovado")
        async def estoque(d):
            log.append("sem estoque"); await broker.publish_event("EstoqueIndisponivel", d)

        @event_handler("EstoqueIndisponivel")
        async def estorno(d):
            log.append("estornar"); await broker.publish_event("PagamentoEstornado", d)

        @event_handler("PagamentoEstornado")
        async def cancelar(d):
            log.append("cancelar")

        dispatch = make_dispatcher(broker)
        for e in ["PedidoCriado", "PagamentoAprovado", "EstoqueIndisponivel", "PagamentoEstornado"]:
            await broker.subscribe(e, dispatch)
        await broker.publish_event("PedidoCriado", {"pedido": 42})
        await broker.drain()
        assert log == ["cobrar", "sem estoque", "estornar", "cancelar"]
    run(go())


def test_compensacao_que_falha_termina_em_failed():
    async def go():
        broker, saga, log = await build(STEPS, fail_on="ReservarEstoque")
        async def quebra(d):
            log.append("EstornarPagamento"); raise RuntimeError("gateway fora")
        command_handler("EstornarPagamento")(quebra)
        await saga.start("s1", {})
        inst = await saga.wait("s1", timeout=2)
        await broker.drain()
        assert inst.state == FAILED
        assert "CancelarPedido" not in log
        assert "gateway fora" in inst.error
    run(go())


def test_historico_registra_a_saga():
    async def go():
        broker, saga, log = await build(STEPS, fail_on="ReservarEstoque")
        await saga.start("s1", {})
        inst = await saga.wait("s1", timeout=2)
        assert inst.history == [
            "sent:CriarPedido", "ok:CriarPedido",
            "sent:CobrarPagamento", "ok:CobrarPagamento",
            "sent:ReservarEstoque", "fail:ReservarEstoque",
            "sent:EstornarPagamento", "compensated:EstornarPagamento",
            "sent:CancelarPedido", "compensated:CancelarPedido",
        ]
    run(go())
