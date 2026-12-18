import logging
from pytram.registry.command import get_command_handler
from pytram.registry.event import get_event_handler

logger = logging.getLogger(__name__)

SUCCESS = "SUCCESS"
FAILURE = "FAILURE"


def make_dispatcher(broker=None):
    """
    Cria a função que trata cada envelope recebido.

    - "event": chama o @event_handler registrado.
    - "command": chama o @command_handler registrado. Se o comando veio de uma
      saga (tem "reply_to") e há um broker, devolve uma resposta:
      SUCCESS com o retorno do handler (dict ou None), ou FAILURE com o erro.
    """

    async def dispatch(message: dict):
        kind = message.get("kind")
        type_ = message.get("type")
        data = message.get("payload")

        if kind == "event":
            handler = get_event_handler(type_)
            if handler is None:
                logger.warning("Nenhum handler registrado para event:%s", type_)
                return
            await handler(data)
            return

        if kind != "command":
            logger.warning("Tipo de mensagem desconhecido: %s:%s", kind, type_)
            return

        handler = get_command_handler(type_)
        reply_to = message.get("reply_to")
        if handler is None:
            logger.warning("Nenhum handler registrado para command:%s", type_)
            outcome, result = FAILURE, {"error": f"sem handler para {type_}"}
        else:
            try:
                result = await handler(data)
                outcome = SUCCESS
            except Exception as e:  # falha de negócio vira resposta FAILURE
                logger.info("Comando %s falhou: %s", type_, e)
                outcome, result = FAILURE, {"error": str(e)}

        if reply_to and broker is not None:
            await broker.publish(
                reply_to,
                result if isinstance(result, dict) else {},
                kind="reply",
                saga_id=message.get("saga_id"),
                command=type_,
                outcome=outcome,
            )

    return dispatch


# Compatibilidade com a 0.2: dispatcher sem respostas.
dispatch_message = make_dispatcher(None)
