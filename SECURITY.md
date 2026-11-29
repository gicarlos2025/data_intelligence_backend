# Segurança

A entrega é um ambiente de desenvolvimento com identidades sintéticas. O proxy fica vinculado a 127.0.0.1. Preserve esse limite ao executar o Compose da Fase 0.

As roles da API e do worker são distintas e operam sob RLS forçado. O cookie demonstrativo tem assinatura, validade, HttpOnly e SameSite Strict. A autorização em escrita no navegador verifica a origem, e respostas da API usam Cache-Control no-store.

Comunique achados de segurança em canal privado ao responsável pelo produto. Inclua a versão, os fluxos afetados e passos de validação com dados sintéticos. O desenho e os limites do ambiente estão no [registro de segurança](docs/security/THREAT_MODEL.md).
