# ADR 0001 · Monólito modular

**Estado** Aceito na Fase 0.

Usar FastAPI e Celery em processos separados da mesma imagem, com camadas de contrato, aplicação, dados e integração. Cada worker pode continuar evoluindo sem exigir a decomposição do domínio. O custo é manter compatibilidade entre versões de procedimentos publicados e jobs pendentes.
