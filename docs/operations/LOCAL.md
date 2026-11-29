# Operação local

O Compose cria uma rede interna para API, Celery, Redis e PostgreSQL. A rede de borda contém o Caddy, publicado em 127.0.0.1. Os volumes persistem o banco, a fila Redis em AOF e o adaptador de arquivos. As imagens têm versões e digests fixos.

- Consulte o estado dos contêineres com `docker compose ps -a`.
- A fila confirma após conclusão. A concorrência local é 2, com uma entrega antecipada por processo.
- Consulte logs com `docker compose logs --tail=100 api worker`.
- Os jobs registram duração, os logs guardam estados e o worker mede contagem e duração em OpenTelemetry. Defina `OTEL_CONSOLE_METRICS=true` para exportar ao console local.
- O arquivo `.env.example` define chaves de desenvolvimento. Para mudar senhas de um volume PostgreSQL já inicializado, faça rotação explícita das roles e atualize as variáveis dos serviços.

## Backup lógico das amostras

```sh
docker compose exec -T postgres sh -c 'pg_dump -U di_migrator -d "$POSTGRES_DB" -Fc' > di-local.dump
docker compose exec -T postgres pg_restore --list < di-local.dump
```

Valide restaurações em banco isolado. Separe credenciais e domínios autorizados, habilite TLS e conclua as fases de identidade, segurança e operação antes de preparar produção.

## Build atrás de proxy TLS

Quando a rede de execução usa uma CA privada, informe o bundle de certificados confiáveis do host como segredo de BuildKit. Esse arquivo é consumido no passo de download de dependências.

```sh
docker build --secret id=build_ca,src=/etc/ssl/certs/ca-certificates.crt \
  -f backend/Dockerfile -t data-intelligence-backend:0.1.0-local .
docker compose up --no-build -d --wait
```

## Validação em Linux com armazenamento Docker limitado

Este modo usa PostgreSQL e Redis no Compose. A API, o worker e o Caddy executam no host, mantendo todos os listeners em loopback. Use Python 3.12, uv e Caddy 2.11.4 no PATH. Os comandos abaixo usam os valores locais padrão de `.env.example`.

Na raiz, inicie os serviços de dados.

```sh
docker compose -f compose.yaml -f infrastructure/compose.loopback.yaml up -d --wait postgres redis
cd backend
uv sync --locked
export DATABASE_URL=postgresql+psycopg://di_migrator:di_migrator_local_only@127.0.0.1:55486/data_intelligence
uv run --locked alembic upgrade head
uv run --locked python -m app.modules.auth.seed
```

Em outro terminal, dentro de `backend/`, inicie a API.

```sh
export DATABASE_URL=postgresql+psycopg://di_api:di_api_local_only@127.0.0.1:55486/data_intelligence
export REDIS_URL=redis://127.0.0.1:56386/0
uv run --locked uvicorn app.main:app --host 127.0.0.1 --port 8185 --no-access-log
```

Em outro terminal, dentro de `backend/`, inicie o worker.

```sh
export DATABASE_URL=postgresql+psycopg://di_worker:di_worker_local_only@127.0.0.1:55486/data_intelligence
export REDIS_URL=redis://127.0.0.1:56386/0
uv run --locked celery -A app.workers.celery_app:celery_app worker --loglevel=INFO --concurrency=2
```

Em outro terminal, na raiz, configure e inicie o proxy local.

```sh
validation_caddy_dir="$(mktemp -d)"
sed 's@^:8080 {@http://127.0.0.1:8186 {@;s@api:8000@127.0.0.1:8185@' \
  infrastructure/caddy/Caddyfile > "$validation_caddy_dir/Caddyfile"
XDG_CONFIG_HOME="$validation_caddy_dir/config" XDG_DATA_HOME="$validation_caddy_dir/data" \
  caddy run --config "$validation_caddy_dir/Caddyfile" --adapter caddyfile
```

Em `backend/`, execute `DI_INTEGRATION=1 uv run --locked pytest` e `uv run --locked python ../scripts/smoke.py`. Encerre os três processos com Ctrl+C e execute `docker compose -f compose.yaml -f infrastructure/compose.loopback.yaml down` na raiz para parar os dois serviços de dados.
