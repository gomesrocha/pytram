import asyncio
from pytram.messaging.rabbitmq import RabbitMQAdapter
from pytram.dispatcher import make_dispatcher
from pytram.registry.event import event_handler

broker = RabbitMQAdapter("amqp://guest:guest@localhost/")
fim = asyncio.Event()

# Cada serviço só conhece os próprios passos: ouve um evento, publica outro
@event_handler("PedidoCriado")
async def pagamento_cobra(dados):
    print("[pagamento] cobrado R$", dados["valor"])
    await broker.publish_event("PagamentoAprovado", dados)

@event_handler("PagamentoAprovado")
async def estoque_reserva(dados):
    print("[estoque]   produto esgotado")
    await broker.publish_event("EstoqueIndisponivel", dados)

@event_handler("EstoqueIndisponivel")
async def pagamento_estorna(dados):
    print("[pagamento] estornado")
    await broker.publish_event("PagamentoEstornado", dados)

@event_handler("PagamentoEstornado")
async def pedido_cancela(dados):
    print("[pedidos]   pedido", dados["pedido"], "cancelado")
    fim.set()

async def main():
    await broker.connect()
    despachar = make_dispatcher(broker)
    for evento in ["PedidoCriado", "PagamentoAprovado",
                   "EstoqueIndisponivel", "PagamentoEstornado"]:
        await broker.subscribe(evento, despachar)

    print("[pedidos]   pedido 42 criado")
    await broker.publish_event("PedidoCriado", {"pedido": 42, "valor": 250.0})
    await asyncio.wait_for(fim.wait(), timeout=10)
    await broker.close()

asyncio.run(main())
