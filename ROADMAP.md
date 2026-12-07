# Roadmap · MVP 1.0 Universal

| Fase | Escopo | Estado |
| --- | --- | --- |
| 00 | Fundação técnica | Implementada e validada em execução híbrida. Validação do Compose integral pendente neste ambiente. |
| 01 | Identidade e segurança | Implementada e validada com provedor OIDC simulado e PostgreSQL real. Validação com Google real pendente de credenciais autorizadas. |
| 02 | Planos e franquias | Implementada e validada com PostgreSQL real, com regras comerciais provisórias. Aguarda decisão do fundador sobre [as pendências](docs/product/DECISOES_PENDENTES.md). |
| 03 | Ingestão segura | Implementada e validada em PostgreSQL e no Compose com arquivos sintéticos. |
| 04 | Reconhecimento estrutural | Implementada e validada em PostgreSQL e no Compose com arquivos sintéticos enviados pela API. |
| 05 | Semântica e normalização | Planejada |
| 06 | Motor de procedimentos | Planejada |
| 07 | Análise exploratória | Planejada |
| 08 | Qualidade e duplicidades | Planejada |
| 09 | Motor de conciliação | Planejada |
| 10 | Consolidação e comparação | Planejada |
| 11 | KPIs e dashboards | Planejada |
| 12 | Motor conversacional | Planejada |
| 13 | Inteligência artificial | Planejada |
| 14 | Exportações | Planejada |
| 15 | Perfis e procedimentos recorrentes | Planejada |
| 16 | Retenção e histórico | Planejada |
| 17 | Telemetria consolidada | Planejada |
| 18 | Integração frontend | Planejada |
| 19 | Segurança e desempenho | Planejada |
| 20 | Lançamento gratuito | Planejada |
| 21 | Monetização | Planejada |

## Proposta para a Fase 01

Integrar Google OAuth 2.0 e OpenID Connect após aprovação do fundador. Validar assinaturas pelas chaves do emissor e conferir emissor, audiência, expiração, state, nonce e PKCE. Identificar a conta por emissor e subject, provisionar o tenant de forma idempotente e criar a associação ao Básico em transação. Implementar sessões com revogação, proteção CSRF e auditoria.

O aceite inclui testes com provedor simulado para identidade válida, callback inválido, repetição de login, expiração, revogação e isolamento entre duas empresas. A validação com Google real depende da configuração autorizada de credenciais e origens.
