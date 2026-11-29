# Data Intelligence SaaS · Backend 0.1.0

Fundação técnica da Fase 0 do MVP 1.0 Universal. A API executa um procedimento real de reconhecimento estrutural e estatística básica sobre três arquivos sintéticos. PostgreSQL mantém os estados, Redis transporta a fila e Celery processa as execuções. Caddy fornece uma entrada HTTP local.

## Executar

Requisitos para subir o ambiente: Docker com BuildKit e Docker Compose v2. Para executar os testes no host, use Python 3.12 e uv. A instalação de dependências e imagens requer acesso aos registros públicos.

```sh
cp .env.example .env
docker compose build api
docker compose up --no-build -d --wait
curl -fsS http://127.0.0.1:8186/health/ready
```

O [modo híbrido validado](docs/operations/LOCAL.md#validação-em-linux-com-armazenamento-docker-limitado) é uma alternativa para ambientes com pouco espaço no armazenamento do Docker.

A interface OpenAPI fica em `http://127.0.0.1:8186/docs`. A origem de desenvolvimento, a porta local e parâmetros da sessão podem ser configurados em `.env`. A senha de sessão fica vazia no exemplo para gerar uma chave efêmera na API. Os valores de banco do exemplo são credenciais exclusivamente locais de desenvolvimento.

## Executar uma análise

```sh
cd backend
uv sync --locked
uv run --locked python ../scripts/smoke.py
```

O script entra com uma identidade simulada, envia as três chaves de amostra pela API, aguarda o worker e imprime as estatísticas persistidas. As opções reproduzíveis são `regular`, `displaced` e `regional`.

## Migrações

O serviço `migrate` aplica `alembic upgrade head` e carrega os tenants sintéticos antes da API e do worker. Para aplicar as migrações após uma alteração de schema, reconstrua a imagem e invoque o comando:

```sh
docker compose build api
docker compose run --rm migrate alembic upgrade head
```

## Testes e qualidade

Com o Compose em execução, a suíte completa verifica as duas empresas no PostgreSQL e a comunicação HTTP com o worker.

```sh
cd backend
uv sync --locked
uv run --locked ruff check app tests migrations ../scripts
uv run --locked ruff format --check app tests migrations ../scripts
uv run --locked mypy
uv run --locked pytest -m "not integration"
DI_INTEGRATION=1 uv run --locked pytest -m integration
```

Se a porta mudar, configure `DI_TEST_BASE_URL` para a suíte e use `--base-url` no script de demonstração. Para encerrar os serviços preservando os volumes, execute `docker compose down` na raiz.

## Referências

- [Escopo do MVP](docs/product/MVP_1.0.md)
- [Arquitetura](docs/architecture/ARCHITECTURE.md)
- [Modelo de dados](docs/architecture/DATA_MODEL.md)
- [Contratos da API](docs/api/API_CONTRACTS.md)
- [Operação local](docs/operations/LOCAL.md)
- [Registro de implementação](IMPLEMENTATION_LOG.md)
- [Roadmap](ROADMAP.md)
