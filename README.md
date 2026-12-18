# PyTram

**PyTram** é um framework Python para orquestração de Sagas assíncronas, inspirado no [Eventuate Tram](https://eventuate.io/docs/manual/eventuate-tram/). Ele foi criado para facilitar a coordenação de transações distribuídas em sistemas baseados em microsserviços.

---

## ✨ Recursos

- Orquestração de Sagas com múltiplos passos, um comando por vez, com resposta de cada participante
- Compensações em ordem inversa quando um participante responde com falha
- Sagas coreografadas com `@event_handler` e `broker.publish_event`
- Broker em memória (`InMemoryBroker`) para testes
- Adaptador para RabbitMQ (via `aio-pika`)
- Repositório de Sagas em memória
- Suporte a tolerância a falhas via `pyfaulttolerance`
- Totalmente assíncrono e extensível

---

## 📦 Instalação

Você pode instalar via PyPI:

```bash
pip install pytram-saga
```

---
## 🚀 Exemplo de Uso

### Saga orquestrada

```python
from pytram.messaging.rabbitmq import RabbitMQAdapter
from pytram.dispatcher import make_dispatcher
from pytram.registry.command import command_handler
from pytram.persistence.memory import InMemorySagaRepository
from pytram.saga.step import SagaStep
from pytram.saga.orchestrator import SagaOrchestrator

@command_handler("CobrarPagamento")
async def cobrar(dados):
    return {"transacao": "tx-77"}   # o retorno é somado aos dados da saga

@command_handler("ReservarEstoque")
async def reservar(dados):
    raise RuntimeError("estoque indisponível")   # vira uma resposta FAILURE

async def main():
    broker = RabbitMQAdapter("amqp://guest:guest@localhost/")
    await broker.connect()
    despachar = make_dispatcher(broker)          # executa e responde à saga
    for fila in ["CriarPedido", "CobrarPagamento", "ReservarEstoque",
                 "EstornarPagamento", "CancelarPedido"]:
        await broker.subscribe(fila, despachar)

    passos = [
        SagaStep("CriarPedido",     "CancelarPedido"),
        SagaStep("CobrarPagamento", "EstornarPagamento"),
        SagaStep("ReservarEstoque"),
    ]
    saga = SagaOrchestrator("CompraSaga", passos, broker, InMemorySagaRepository())
    await saga.start("saga-001", {"pedido": 42, "valor": 250.0})
    final = await saga.wait("saga-001", timeout=10)
    print(final.state)   # COMPENSATED
```

Estados: `STARTED` → `COMPLETED`, ou `STARTED` → `COMPENSATING` → `COMPENSATED`.
Se uma compensação falhar, a saga termina em `FAILED` e `instance.error` descreve o motivo.

### Saga coreografada

```python
from pytram.registry.event import event_handler

@event_handler("PedidoCriado")
async def pagamento_cobra(dados):
    await broker.publish_event("PagamentoAprovado", dados)

@event_handler("EstoqueIndisponivel")
async def pagamento_estorna(dados):
    await broker.publish_event("PagamentoEstornado", dados)
```

Exemplos completos em `examples/`. Testes: `pytest -q tests`.

### Mudanças na 0.3.0

- `SagaOrchestrator` espera a resposta de cada participante (`await_replies=True`). Use `await_replies=False` para o comportamento da 0.2.
- Uma falha compensa todos os passos já concluídos, mesmo que o passo que falhou não tenha compensação.
- Novo `pytram.dispatcher.make_dispatcher(broker)`, que agora faz parte do pacote.
- `BrokerAdapter` ganhou `send(destino, envelope)` (abstrato), `publish(..., kind=...)` e `publish_event(...)`. Adaptadores próprios precisam implementar `send`.
- A retentativa (`retry_async`) passou a envolver cada publicação, e não o `start`. O `CircuitBreaker` do `start` foi removido.

---
## 📚 Estrutura da Arquitetura
```
+--------------------+
|  SagaOrchestrator  |
+---------+----------+
          |
          v
+--------------------+
| SagaStep Executor  |
+---------+----------+
          |
          v
+--------------------+
|  RabbitMQAdapter   | ---> Fila de Comando (via aio-pika)
+--------------------+

Repositório: InMemorySagaRepository

```
---
## 🙋 Contribuições

Contribuições são bem-vindas! Por favor, abra um issue ou envie um pull request.