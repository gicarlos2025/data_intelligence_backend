# DI-BE-002 · Planos e franquias (Fase 02)

**Data** 07/12/2026
**Objetivo** Aplicar a franquia do plano a cada análise, sem divergência entre uso e execuções, e expor o consumo à interface.

## Entrega

- `app/modules/quota/service.py`: medição de uso, reserva e erro `QUOTA_EXCEEDED`.
- `app/modules/analyses/service.py`: a reserva ocorre na transação que cria o job, apenas para solicitações novas.
- `migrations/versions/0004_quota.py`: `quota_reservations`, RLS, preenchimento de jobs anteriores e trigger de ciclo de vida.
- `GET /usage` e `GET /subscriptions/current`, com o formato que o frontend já espera.
- `tests/test_quota.py`: 8 testes com PostgreSQL.

## Decisões

- **Reservar no banco, na mesma transação do job:** uma falha após o commit não deixa franquia consumida sem job, nem job sem reserva.
- **Trigger para finalizar:** worker e cancelamento não precisam conhecer a franquia, e nenhum caminho novo pode esquecê-la.
- **Advisory lock em vez de `FOR UPDATE`:** `FOR UPDATE` exigiria `UPDATE` em `tenant_plans` para `di_api`.
- **Regras provisórias:** janela móvel e devolução em falha. Registradas em [DECISOES_PENDENTES.md](../product/DECISOES_PENDENTES.md).

## Verificação

Mesmos comandos do DI-BE-001, com a migração `0004_quota` aplicada. Resultado: 36 passaram e 7 foram pulados (suíte do Compose). Ruff e Mypy sem erros. Migração testada em downgrade e upgrade.

Cobertura: franquia cheia no Básico, bloqueio da sexta análise com data de liberação, idempotência sem consumo, 12 requisições concorrentes (5 aceitas e 7 recusadas), devolução em cancelamento e falha, consumo em sucesso, liberação ao fim da janela, isolamento entre tenants, `di_api` sem escrita direta e plano indisponível.

## Limitações

- O limite `maxBytes` é publicado, mas só será aplicado na ingestão (Fase 03), pois a Fase 0 não recebe arquivos.
- Os testes substituem o envio à fila (Redis) e alteram o estado do job por SQL administrativo. O worker real não foi exercitado com a franquia, e o Compose integral não foi reexecutado.
- Não há reconciliação periódica de reservas presas em `reserved` se um job nunca terminar.
- `GET /users/me`, `rights` e `plans` com campos extras ainda não foram alinhados ao frontend (Fase 18).
