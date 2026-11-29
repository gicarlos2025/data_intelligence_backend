# Contratos REST da Fase 0

A fonte executável é `GET /openapi.json`, com documentação navegável em `/docs`. A [captura do contrato verificado](openapi.json) acompanha esta entrega. Todos os recursos de produto têm prefixo `/api/v1`.

| Método e caminho | Contrato |
| --- | --- |
| `GET /health/live` | Valida o processo HTTP. |
| `GET /health/ready` | Valida a relação de execuções no PostgreSQL e ping no Redis. Retorna 503 se uma dependência não estiver acessível. |
| `GET /api/v1/status` | Versão, fase, ambiente e versão do catálogo comercial. |
| `GET /api/v1/plans` | Básico e Plus. O campo `available` identifica a habilitação. |
| `POST /api/v1/dev/session` | Recebe `profile` sintético e define cookie HttpOnly. |
| `GET /api/v1/me` | Perfil simulado, tenant, workspace e papel autorizados. |
| `POST /api/v1/auth/logout` | Remove o cookie de demonstração. |
| `GET /api/v1/procedures` | Lista o procedimento demonstrativo e suas amostras. |
| `GET /api/v1/procedures/{id}` | Definição e versão do procedimento. |
| `GET /api/v1/procedures/{id}/schema` | JSON Schema da solicitação. |
| `POST /api/v1/analyses` | Cria ou reutiliza execução. Requer cookie e cabeçalho `Idempotency-Key`. Retorna 202 e Location. |
| `GET /api/v1/analyses/{id}` | Estado, duração e identificador do resultado quando disponível. |
| `POST /api/v1/analyses/{id}/cancel` | Cancela enquanto estiver em fila. |
| `GET /api/v1/analyses/{id}/results` | Perfil de estrutura, estatística, posição e metadados de origem. |

```json
{"procedureId": "structural-profile", "fixtureKey": "regional"}
```

A API retorna `queued`, `processing`, `completed`, `failed` ou `cancelled`. Erros de produto têm `code`, `message` e `requestId`. Recursos fora do contexto retornam `ANALYSIS_NOT_FOUND`, inclusive ao cancelar. Reusar a chave para parâmetros diferentes retorna `IDEMPOTENCY_CONFLICT`. Uma falha transitória de publicação retorna `QUEUE_UNAVAILABLE` e pede a mesma chave para a retomada.

## Integração com o frontend existente

`/plans` usa a forma de catálogo consumida pelo frontend. A superfície demonstrativa publica `/me` e o resultado por `/analyses/{id}/results`. O cliente existente tem contratos provisórios como `/auth/session`, `/uploads`, `/usage` e `/results/{id}`. A adaptação ao contrato oficial acompanha as fases de OAuth, ingestão, planos e integração. Um resultado de demonstração descreve o schema e a estatística e serve para homologar o fluxo assíncrono; a forma do dashboard será definida na fase correspondente.
