import aio_pika
import json
from typing import Callable, Any
from .base import BrokerAdapter


class RabbitMQAdapter(BrokerAdapter):
    """
    Implementação do BrokerAdapter usando RabbitMQ com o aio-pika.
    Usa a exchange padrão: o nome do destino é o nome da fila.
    """

    def __init__(self, url: str):
        self.url = url
        self.connection = None
        self.channel = None

    async def connect(self):
        self.connection = await aio_pika.connect_robust(self.url)
        self.channel = await self.connection.channel()

    async def close(self):
        if self.connection:
            await self.connection.close()

    async def send(self, destination: str, envelope: dict):
        await self.channel.declare_queue(destination, durable=True)
        await self.channel.default_exchange.publish(
            aio_pika.Message(
                body=json.dumps(envelope).encode(),
                delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
            ),
            routing_key=destination,
        )

    async def subscribe(self, queue: str, handler: Callable[[dict], Any]):
        q = await self.channel.declare_queue(queue, durable=True)

        async def callback(message: aio_pika.IncomingMessage):
            async with message.process():
                body = json.loads(message.body.decode())
                await handler(body)

        await q.consume(callback)
