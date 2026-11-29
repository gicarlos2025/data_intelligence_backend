# Arquitetura da Fase 0

O backend é um monólito modular executado em processos de entrada HTTP e workers escaláveis independentemente. Ambos usam a mesma imagem e credenciais operacionais distintas.

```mermaid
flowchart LR
    Client[Cliente local] --> Caddy
    Caddy --> API[FastAPI]
    API --> DB[(PostgreSQL)]
    API --> Queue[(Redis)]
    Queue --> Worker[Celery]
    Worker --> DB
    Worker --> Fixture[Arquivos sintéticos]
    Worker --> Metrics[Logs JSON e OpenTelemetry]
    Migration[Alembic e seed] --> DB
```

| Camada | Implementação |
| --- | --- |
| Entrada | FastAPI, Pydantic, OpenAPI, erros e origem autorizada |
| Aplicação | Identidade sintética, registro de planos, criação e consulta de execução |
| Domínio | Portas tipadas em `app/contracts.py` |
| Analítica | Leitura, inferência, reconhecimento e estatísticas por amostra |
| Persistência | SQLAlchemy, migrações explícitas, RLS e contexto transacional |
| Integrações | Adaptadores simulados e armazenamento local |
| Fila | Redis e Celery com mensagem JSON, IDs da execução e confirmação tardia |
| Observabilidade | Logs de eventos, tempos em PostgreSQL e instrumentação OpenTelemetry |

A API confirma a transação antes de publicar na fila. A chave de idempotência é única por sessão e solicitante. Repetir uma solicitação em fila com a mesma chave volta a publicar a mesma execução. O worker aplica lock consultivo por job e ignora mensagens referentes a estados terminais. A configuração de desenvolvimento usa timeout do worker de 30 segundos e visibilidade da mensagem de 120 segundos. São valores de operação do ambiente, a serem substituídos por limites validados.

A recuperação automática de execução gravada entre o commit e uma tentativa de publicação interrompida fica para a evolução do dispatcher. Na Fase 0, o cliente recupera esse caso repetindo a mesma chave.
