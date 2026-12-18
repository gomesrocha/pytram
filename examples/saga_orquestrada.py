import asyncio
from pytram.messaging.rabbitmq import RabbitMQAdapter
from pytram.dispatcher import make_dispatcher
from pytram.registry.command import command_handler
from pytram.persistence.memory import InMemorySagaRepository
from pytram.saga.step import SagaStep
from pytram.saga.orchestrator import SagaOrchestrator

# 1. Participantes: cada serviço registra os comandos que sabe executar
@command_handler("CriarPedido")
async def criar_pedido(dados):
    print("[pedidos]   pedido", dados["pedido"], "criado")

@command_handler("CobrarPagamento")
async def cobrar(dados):
    print("[pagamento] cobrado R$", dados["valor"])
    return {"transacao": "tx-77"}            # vai para os dados da saga

@command_handler("ReservarEstoque")
async def reservar(dados):
    raise RuntimeError("estoque indisponível")  # falha de negócio

@command_handler("EstornarPagamento")
async def estornar(dados):
    print("[pagamento] estornada", dados["transacao"])

@command_handler("CancelarPedido")
async def cancelar(dados):
    print("[pedidos]   pedido", dados["pedido"], "cancelado")

async def main():
    broker = RabbitMQAdapter("amqp://guest:guest@localhost/")
    await broker.connect()
    despachar = make_dispatcher(broker)       # executa e responde
    for fila in ["CriarPedido", "CobrarPagamento", "ReservarEstoque",
                 "EstornarPagamento", "CancelarPedido"]:
        await broker.subscribe(fila, despachar)

    # 2. A partitura: passos e compensações, num só lugar
    passos = [
        SagaStep("CriarPedido",     "CancelarPedido"),
        SagaStep("CobrarPagamento", "EstornarPagamento"),
        SagaStep("ReservarEstoque"),
    ]
    saga = SagaOrchestrator("CompraSaga", passos, broker, InMemorySagaRepository())

    # 3. Inicia e espera o estado final
    await saga.start("saga-001", {"pedido": 42, "valor": 250.0})
    final = await saga.wait("saga-001", timeout=10)
    print("estado:", final.state, "|", final.error)
    await broker.close()

asyncio.run(main())
