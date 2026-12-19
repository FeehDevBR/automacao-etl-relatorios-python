"""ETL automático de relatórios de vendas.

Extrai um CSV «sujo», normaliza datas/valores/categorias, põe linhas
inválidas em quarentena, remove duplicados, deteta anomalias (IQR)
e gera relatórios JSON, CSV e Markdown. Apenas biblioteca padrão.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import statistics
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

COLUNAS_OBRIGATORIAS = {"data", "produto", "categoria", "valor"}
FORMATOS_DATA = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d/%m/%y")


def ler_valor(texto: str) -> Decimal:
    """Aceita '1.299,90 €', '€ 1234.56', '25,50', '(10,00)' (negativo)."""
    if texto is None:
        raise ValueError("valor em falta")
    limpo = str(texto).strip().replace("\xa0", " ")
    negativo = limpo.startswith("(") and limpo.endswith(")")
    limpo = re.sub(r"(?i)(r\$|eur|usd|€|\$|£)", "", limpo)
    limpo = limpo.strip().strip("()").replace(" ", "")
    if not limpo:
        raise ValueError("valor em falta")
    if "," in limpo and "." in limpo:
        if limpo.rfind(",") > limpo.rfind("."):  # 1.299,90
            limpo = limpo.replace(".", "").replace(",", ".")
        else:  # 1,299.90
            limpo = limpo.replace(",", "")
    elif "," in limpo:  # 25,50
        limpo = limpo.replace(",", ".")
    try:
        valor = Decimal(limpo)
    except InvalidOperation as exc:
        raise ValueError(f"valor inválido: {texto!r}") from exc
    return -valor if negativo else valor


def ler_data(texto: str) -> date:
    limpo = (texto or "").strip()
    for formato in FORMATOS_DATA:
        try:
            return datetime.strptime(limpo, formato).date()
        except ValueError:
            continue
    raise ValueError(f"data inválida: {texto!r}")


def normalizar(texto: str | None) -> str:
    return re.sub(r"\s+", " ", (texto or "").strip())


@dataclass
class Venda:
    data: date
    produto: str
    categoria: str
    valor: Decimal
    quantidade: int = 1

    @property
    def receita(self) -> Decimal:
        return self.valor * self.quantidade

    def chave(self) -> tuple:
        return (self.data, self.produto.casefold(), self.categoria.casefold(),
                self.valor, self.quantidade)

    def para_dict(self) -> dict:
        return {"data": self.data.isoformat(), "produto": self.produto,
                "categoria": self.categoria, "valor": float(self.valor),
                "quantidade": self.quantidade,
                "receita": float(self.receita)}


@dataclass
class ResultadoETL:
    vendas: list[Venda] = field(default_factory=list)
    erros: list[dict] = field(default_factory=list)
    duplicadas: int = 0
    total_linhas: int = 0


def _detetar_delimitador(amostra: str) -> str:
    try:
        return csv.Sniffer().sniff(amostra, delimiters=";,\t").delimiter
    except csv.Error:
        primeira = amostra.splitlines()[0] if amostra.splitlines() else ""
        return max(";,\t", key=primeira.count)


def extrair(caminho: Path) -> ResultadoETL:
    """Lê e limpa o CSV. Linhas más vão para `erros`, não param o ETL."""
    texto = caminho.read_text(encoding="utf-8-sig")
    delimitador = _detetar_delimitador(texto[:4096])
    leitor = csv.DictReader(io.StringIO(texto), delimiter=delimitador)
    if not leitor.fieldnames:
        raise ValueError("o CSV não tem cabeçalho")
    mapa = {normalizar(nome).lower(): nome for nome in leitor.fieldnames if nome}
    em_falta = COLUNAS_OBRIGATORIAS - set(mapa)
    if em_falta:
        raise ValueError(f"colunas obrigatórias em falta: {sorted(em_falta)}")
    resultado = ResultadoETL()
    vistas: set[tuple] = set()
    for numero, linha in enumerate(leitor, start=2):
        if not linha or all(not normalizar(v) for v in linha.values() if v):
            continue
        resultado.total_linhas += 1
        try:
            produto = normalizar(linha[mapa["produto"]])
            categoria = normalizar(linha[mapa["categoria"]]).title()
            if not produto or not categoria:
                raise ValueError("produto/categoria em falta")
            quantidade_texto = "1"
            if "quantidade" in mapa:
                quantidade_texto = normalizar(linha[mapa["quantidade"]]) or "1"
            quantidade = int(ler_valor(quantidade_texto))
            if quantidade <= 0:
                raise ValueError("quantidade deve ser positiva")
            venda = Venda(data=ler_data(linha[mapa["data"]]), produto=produto,
                          categoria=categoria,
                          valor=ler_valor(linha[mapa["valor"]]),
                          quantidade=quantidade)
        except (ValueError, TypeError) as exc:
            resultado.erros.append({"linha": numero, "motivo": str(exc),
                                    "conteudo": {k: v for k, v in linha.items() if k}})
            continue
        if venda.chave() in vistas:
            resultado.duplicadas += 1
            continue
        vistas.add(venda.chave())
        resultado.vendas.append(venda)
    resultado.vendas.sort(key=lambda v: (v.data, v.produto.casefold()))
    return resultado


def _dinheiro(valor: Decimal | float) -> float:
    return round(float(valor), 2)


def agregar(vendas: list[Venda], top: int = 5) -> dict:
    if not vendas:
        return {"registos": 0, "receita_total": 0.0, "ticket_medio": 0.0,
                "mediana_receita": 0.0, "minimo": 0.0, "maximo": 0.0,
                "por_categoria": {}, "por_mes": {}, "top_produtos": []}
    receitas = [v.receita for v in vendas]
    total = sum(receitas, Decimal("0"))
    por_categoria: dict[str, dict] = {}
    agrupado: dict[str, list[Venda]] = defaultdict(list)
    for venda in vendas:
        agrupado[venda.categoria].append(venda)
    for categoria, itens in sorted(agrupado.items()):
        por_categoria[categoria] = {
            "registos": len(itens),
            "receita": _dinheiro(sum((i.receita for i in itens), Decimal("0"))),
        }
    por_mes: Counter = Counter()
    receita_mes: dict[str, Decimal] = defaultdict(Decimal)
    for venda in vendas:
        mes = venda.data.strftime("%Y-%m")
        por_mes[mes] += 1
        receita_mes[mes] += venda.receita
    receita_produto: dict[str, Decimal] = defaultdict(Decimal)
    for venda in vendas:
        receita_produto[venda.produto] += venda.receita
    top_produtos = [{"produto": nome, "receita": _dinheiro(receita)}
                    for nome, receita in sorted(receita_produto.items(),
                                                key=lambda par: par[1],
                                                reverse=True)[:top]]
    return {
        "registos": len(vendas),
        "receita_total": _dinheiro(total),
        "ticket_medio": _dinheiro(total / len(vendas)),
        "mediana_receita": _dinheiro(statistics.median(receitas)),
        "minimo": _dinheiro(min(receitas)),
        "maximo": _dinheiro(max(receitas)),
        "por_categoria": por_categoria,
        "por_mes": {mes: {"registos": por_mes[mes],
                          "receita": _dinheiro(receita_mes[mes])}
                    for mes in sorted(por_mes)},
        "top_produtos": top_produtos,
    }


def detetar_anomalias(vendas: list[Venda]) -> list[dict]:
    """Receitas fora de [Q1 - 1,5×IQR, Q3 + 1,5×IQR]."""
    if len(vendas) < 4:
        return []
    receitas = sorted(float(v.receita) for v in vendas)
    q1, _mediana, q3 = statistics.quantiles(receitas, n=4, method="inclusive")
    iqr = q3 - q1
    inferior, superior = q1 - 1.5 * iqr, q3 + 1.5 * iqr
    return [v.para_dict() for v in vendas
            if float(v.receita) < inferior or float(v.receita) > superior]


def formatar_euro(valor: float | Decimal) -> str:
    texto = f"{float(valor):,.2f}"  # 18,432.75
    texto = texto.replace(",", " ").replace(".", ",")
    return f"{texto} €"


def relatorio_markdown(resumo: dict, resultado: ResultadoETL,
                       anomalias: list[dict]) -> str:
    linhas = ["# Relatório de vendas", "",
              f"- Registos válidos: **{resumo['registos']}** "
              f"(duplicados removidos: {resultado.duplicadas}; "
              f"rejeitados: {len(resultado.erros)})",
              f"- Receita total: **{formatar_euro(resumo['receita_total'])}**",
              f"- Ticket médio: {formatar_euro(resumo['ticket_medio'])} | "
              f"mediana: {formatar_euro(resumo['mediana_receita'])}", "",
              "## Por categoria", "",
              "| Categoria | Registos | Receita |", "| --- | --- | --- |"]
    for categoria, dados in resumo["por_categoria"].items():
        linhas.append(f"| {categoria} | {dados['registos']} | "
                      f"{formatar_euro(dados['receita'])} |")
    linhas += ["", "## Por mês", "", "| Mês | Registos | Receita |",
               "| --- | --- | --- |"]
    for mes, dados in resumo["por_mes"].items():
        linhas.append(f"| {mes} | {dados['registos']} | "
                      f"{formatar_euro(dados['receita'])} |")
    linhas += ["", "## Produtos com maior receita", ""]
    for item in resumo["top_produtos"]:
        linhas.append(f"- {item['produto']}: {formatar_euro(item['receita'])}")
    linhas += ["", f"## Anomalias para rever ({len(anomalias)})", ""]
    if anomalias:
        for item in anomalias:
            linhas.append(f"- {item['data']} {item['produto']}: "
                          f"{formatar_euro(item['receita'])}")
    else:
        linhas.append("- Nenhuma.")
    if resultado.erros:
        linhas += ["", "## Linhas rejeitadas", ""]
        for erro in resultado.erros:
            linhas.append(f"- Linha {erro['linha']}: {erro['motivo']}")
    return "\n".join(linhas) + "\n"


def escrever_saidas(pasta: Path, resultado: ResultadoETL,
                    top: int = 5) -> tuple[dict, list[dict]]:
    pasta.mkdir(parents=True, exist_ok=True)
    resumo = agregar(resultado.vendas, top=top)
    anomalias = detetar_anomalias(resultado.vendas)
    dados = {"resumo": resumo, "anomalias": anomalias,
             "duplicadas_removidas": resultado.duplicadas,
             "erros": resultado.erros,
             "vendas": [v.para_dict() for v in resultado.vendas]}
    (pasta / "relatorio.json").write_text(
        json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")
    with (pasta / "resumo-categorias.csv").open("w", newline="",
                                                 encoding="utf-8") as ficheiro:
        escritor = csv.writer(ficheiro, delimiter=";")
        escritor.writerow(["categoria", "registos", "receita"])
        for categoria, item in resumo["por_categoria"].items():
            escritor.writerow([categoria, item["registos"],
                               f"{item['receita']:.2f}".replace(".", ",")])
    (pasta / "relatorio.md").write_text(
        relatorio_markdown(resumo, resultado, anomalias), encoding="utf-8")
    return resumo, anomalias


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ETL de relatórios de vendas.")
    parser.add_argument("entrada", type=Path, help="CSV de vendas")
    parser.add_argument("--saida", type=Path, default=Path("saida"))
    parser.add_argument("--top", type=int, default=5)
    args = parser.parse_args(argv)
    try:
        resultado = extrair(args.entrada)
    except (OSError, ValueError) as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 2
    resumo, anomalias = escrever_saidas(args.saida, resultado, top=max(1, args.top))
    print(f"Linhas lidas: {resultado.total_linhas} | "
          f"válidas: {len(resultado.vendas)} | "
          f"duplicadas: {resultado.duplicadas} | "
          f"rejeitadas: {len(resultado.erros)}")
    print(f"Receita total: {formatar_euro(resumo['receita_total'])} | "
          f"anomalias assinaladas: {len(anomalias)}")
    print(f"Relatórios escritos em {args.saida}/ "
          "(relatorio.json, resumo-categorias.csv, relatorio.md)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
