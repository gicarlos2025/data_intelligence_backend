# Decisões comerciais pendentes e regras provisórias

O `AGENTS.md` pede registrar as decisões pendentes antes de ligá-las à execução. A Fase 02 aplica as regras abaixo de forma **provisória**. Todas dependem de aprovação do fundador e estão isoladas em `app/modules/quota` e em `plans.v1.json`, para trocar sem refatorar.

| Id | Decisão pendente | Regra provisória aplicada | Alternativas |
| --- | --- | --- | --- |
| `weekly_reset_and_wait` | Como a franquia semanal do Básico renova, e o que significa a "espera de 24 horas" citada no MVP | **Janela móvel de 7 dias.** Cada análise consumida libera sua unidade 7 dias após a solicitação. A espera de 24 horas **não** foi implementada | Semana de calendário com reinício fixo. Espera de 24 horas após esgotar a franquia |
| `monthly_cycle` | Ciclo do Plus | Janela móvel de 30 dias, sem efeito prático porque o Plus não está disponível | Mês de calendário. Ciclo ancorado na data de assinatura |
| `quota_failed_runs` | Cobrança de execuções que falham | Falha do sistema e cancelamento em fila **devolvem** a unidade. Só `completed` consome | Cobrar toda execução iniciada |
| `technical_retention` | Retenção técnica do Básico | Não aplicada. Pertence à Fase 16 | — |
| `monthly_price`, `credit_price_and_validity` | Preço do Plus, preço e validade de créditos | Não aplicadas. Checkout permanece desabilitado | — |
| `max_bytes_scope` | O limite de 2.000.000 bytes é por arquivo ou por análise | Publicado como "total por análise", conforme o MVP. Na ingestão (Fase 03), o limite se aplica à soma dos arquivos do lote. | Limite por arquivo |

## Efeito para quem usa

- Reservar a unidade é atômico com a criação da análise. Repetir a mesma `Idempotency-Key` não consome outra unidade.
- Com a franquia esgotada, a API responde `429 QUOTA_EXCEEDED` com a data da próxima liberação.
