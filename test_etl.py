"""Testes do ETL: python -m unittest -v"""

import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

from etl import (Venda, agregar, detetar_anomalias, escrever_saidas,
                 extrair, formatar_euro, ler_data, ler_valor)


class TestLeitura(unittest.TestCase):
    def test_valores_monetarios(self):
        self.assertEqual(ler_valor("1.299,90 €"), Decimal("1299.90"))
        self.assertEqual(ler_valor("€ 1234.56"), Decimal("1234.56"))
        self.assertEqual(ler_valor("25,50"), Decimal("25.50"))
        self.assertEqual(ler_valor("(10,00)"), Decimal("-10.00"))
        with self.assertRaises(ValueError):
            ler_valor("grátis")

    def test_datas(self):
        esperado = date(2026, 12, 2)
        self.assertEqual(ler_data("2026-12-02"), esperado)
        self.assertEqual(ler_data("02/12/2026"), esperado)
        self.assertEqual(ler_data("02-12-2026"), esperado)
        with self.assertRaises(ValueError):
            ler_data("32/13/2026")

    def test_formatar_euro(self):
        self.assertEqual(formatar_euro(18432.75), "18 432,75 €")


class TestPipeline(unittest.TestCase):
    def escrever_csv(self, conteudo):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        caminho = Path(tmp.name) / "vendas.csv"
        caminho.write_text(conteudo, encoding="utf-8")
        return caminho

    def test_extrair_limpa_e_poe_erros_em_quarentena(self):
        caminho = self.escrever_csv(
            "data;produto;categoria;valor;quantidade\n"
            "2026-12-01; Teclado ; informática ;89,90 €;2\n"
            "2026-12-01;Teclado;Informática;89,90 €;2\n"  # duplicado
            "32/13/2026;Rato;Informática;25,50;1\n"       # data má
            "2026-12-02;Rato;Informática;;1\n")            # sem valor
        resultado = extrair(caminho)
        self.assertEqual(len(resultado.vendas), 1)
        self.assertEqual(resultado.duplicadas, 1)
        self.assertEqual(len(resultado.erros), 2)
        self.assertEqual(resultado.vendas[0].categoria, "Informática")
        self.assertEqual(resultado.vendas[0].receita, Decimal("179.80"))

    def test_colunas_em_falta(self):
        caminho = self.escrever_csv("data;produto\n2026-12-01;Teclado\n")
        with self.assertRaises(ValueError):
            extrair(caminho)

    def test_agregar_e_anomalias(self):
        vendas = [Venda(date(2026, 12, dia), f"Produto {dia}", "Casa",
                        Decimal("20.00")) for dia in range(1, 11)]
        vendas.append(Venda(date(2026, 12, 20), "Servidor", "Informática",
                            Decimal("9999.00")))
        resumo = agregar(vendas)
        self.assertEqual(resumo["registos"], 11)
        self.assertEqual(resumo["receita_total"], 10199.00)
        self.assertEqual(resumo["top_produtos"][0]["produto"], "Servidor")
        anomalias = detetar_anomalias(vendas)
        self.assertEqual([a["produto"] for a in anomalias], ["Servidor"])

    def test_escrever_saidas(self):
        caminho = self.escrever_csv(
            "data,produto,categoria,valor\n"
            "2026-12-01,Teclado,Informática,89.90\n")
        resultado = extrair(caminho)
        with tempfile.TemporaryDirectory() as tmp:
            pasta = Path(tmp) / "saida"
            escrever_saidas(pasta, resultado)
            for nome in ("relatorio.json", "resumo-categorias.csv",
                         "relatorio.md"):
                self.assertTrue((pasta / nome).exists(), nome)
            self.assertIn("Relatório de vendas",
                          (pasta / "relatorio.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
