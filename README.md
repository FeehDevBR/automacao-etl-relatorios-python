# Automação — ETL de Relatórios em Python

Projeto de automação ETL (*extract, transform, load*) em Python, apenas com a biblioteca padrão (Python 3.10+), que transforma um CSV de vendas «sujo» — formatos mistos, espaços a mais, valores em falta — em relatórios limpos e fiáveis em JSON, CSV e Markdown.

## Funcionalidades

- **Extração tolerante:** deteta automaticamente o delimitador (`;`, `,` ou tabulação) e aceita codificação UTF-8 com ou sem BOM.
- **Normalização:** datas em `AAAA-MM-DD`, `DD/MM/AAAA` ou `DD-MM-AAAA`; valores monetários como `1.234,56 €`, `€ 1234.56` ou `1234,56`; categorias com maiúsculas/espaços inconsistentes.
- **Validação com quarentena:** linhas inválidas não param o processo — são recolhidas num relatório de erros com número da linha e motivo.
- **Deduplicação:** registos repetidos (mesma data, produto, categoria e valor) são contados e removidos.
- **Agregações:** total, média, mediana, mínimo/máximo, vendas por categoria e por mês, e os 5 produtos com maior receita.
- **Deteção de anomalias:** valores fora do intervalo interquartil (IQR × 1,5) são assinalados para revisão.
- **Saídas:** `relatorio.json` (dados completos), `resumo-categorias.csv` (para folha de cálculo) e `relatorio.md` (para ler/partilhar).
- Código de saída `0` em sucesso, `2` se o ficheiro ou as colunas obrigatórias estiverem em falta.

## Estrutura

```text
.
├── etl.py                 # CLI + pipeline ETL
├── vendas.exemplo.csv     # dados de exemplo (com erros propositados)
├── test_etl.py            # testes com unittest
└── README.md
```

## Formato de entrada

Colunas obrigatórias: `data`, `produto`, `categoria`, `valor`. A coluna `quantidade` é opcional (por omissão `1`); a receita de cada linha é `valor × quantidade`.

```csv
data;produto;categoria;valor;quantidade
2026-12-01;Teclado;Informática;1.299,90 €;2
02/12/2026; rato ; informática ;25,50;3
```

## Utilização

```bash
python etl.py vendas.exemplo.csv
python etl.py vendas.csv --saida resultados/
python etl.py vendas.csv --saida resultados/ --top 10
```

| Opção | Descrição |
| --- | --- |
| `entrada` | CSV de vendas (obrigatório) |
| `--saida` | Pasta dos relatórios (por omissão `saida/`, criada se não existir) |
| `--top` | Quantos produtos mostrar no ranking (por omissão `5`) |

## Exemplo de saída

```text
Linhas lidas: 128 | válidas: 121 | duplicadas: 3 | rejeitadas: 4
Receita total: 18 432,75 € | anomalias assinaladas: 2
Relatórios escritos em saida/ (relatorio.json, resumo-categorias.csv, relatorio.md)
```

## Testes

```bash
python -m unittest -v
```

Cobrem a leitura de valores monetários e datas em vários formatos, deteção de delimitador, quarentena de linhas inválidas, deduplicação, agregações e deteção de anomalias por IQR.

## Ideias para evoluir

- Ler vários ficheiros de uma pasta; escrever para SQLite; gráficos SVG; comparar dois períodos (mês atual vs. anterior); agendamento mensal automático.
