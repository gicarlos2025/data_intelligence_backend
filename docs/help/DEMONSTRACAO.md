# Executar a demonstração sintética

Suba o ambiente pelo README e execute `uv run --locked python ../scripts/smoke.py` a partir de `backend/`. A execução usa uma sessão sintética e chama o serviço HTTP da máquina local.

| Amostra | Cabeçalho | Registros | Colunas | Campos vazios |
| --- | --- | --- | --- | --- |
| Estoque regular | 1 | 3 | 4 | 1 |
| Protocolos com preâmbulo | 4 | 4 | 4 | 3 |
| Financeiro regional | 1 | 3 | 4 | 2 |

A amostra financeira usa Windows-1252, separador ponto e vírgula e vírgula decimal. O procedimento preserva códigos com zeros à esquerda como texto. As médias esperadas são 20, 10/3 e 600,00, respectivamente.
