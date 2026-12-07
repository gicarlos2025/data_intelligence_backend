# Modelo de dados da Fase 0

As migrações Alembic criam sete tabelas de aplicação. Identificadores são UUID, e datas de eventos usam `timestamptz`.

| Tabela | Relações e restrições |
| --- | --- |
| `users` | Cadastro local com chave UUID |
| `external_identities` | Pertence a usuário com unicidade de emissor e subject |
| `tenants` | Identifica a empresa ou a conta isolada |
| `roles` | Catálogo de papéis de aplicação, com código único |
| `tenant_memberships` | Vínculo único de tenant e usuário com papel |
| `workspaces` | Vinculado a tenant. Restrição única no par tenant e workspace |
| `analysis_jobs` | Restringe workspace e solicitante ao mesmo tenant por chaves estrangeiras compostas. Unicidade de chave por tenant, usuário e sessão |

Fases posteriores adicionaram `tenant_plans`, `auth_sessions`, `audit_events` e `quota_reservations` (migrações 0003 e 0004). `quota_reservations` tem uma linha por job com estado `reserved`, `consumed` ou `released`. Um trigger em `analysis_jobs` atualiza o estado quando o job termina, de modo que a franquia nunca diverge do ciclo de vida da análise.

`analysis_jobs` armazena versão do procedimento, amostra, estado, instantes, duração, código de erro e resultado JSONB. A restrição de estado exige resultado para sucesso e horário de término em estados terminais.

O seed de desenvolvimento instala uma conta, vínculo e workspace em cada uma das empresas A e B. Em cada transação, `SET LOCAL` equivalente por `set_config` delimita tenant, usuário e sessão. As políticas liberam somente o contexto apropriado à role. O catálogo de papéis é global e somente leitura para a API.
