#!/usr/bin/env python3
"""Mapa manual de relacionamentos do DW (dado puro).

FKs reais não existem na raw (espelho de SAP). Este mapa documenta as relações
lógicas conhecidas — fonte: int_comum.* e mart_comum.* já resolvem esses joins
no dbt. Consumido pela tool analisar_relacionamentos.
"""
from typing import List, Dict

RELACIONAMENTOS_DW: List[Dict[str, str]] = [
    # ── Vendas (raw)
    {"origem": "raw_sap.OINV.CardCode", "destino": "raw_sap.OCRD.CardCode", "descricao": "NF saída → cliente"},
    {"origem": "raw_sap.OINV.SlpCode",  "destino": "raw_sap.OSLP.SlpCode", "descricao": "NF saída → vendedor"},
    {"origem": "raw_sap.OINV.BPLId",    "destino": "raw_sap.OBPL.BPLId",   "descricao": "NF saída → filial"},
    {"origem": "raw_sap.INV1.DocEntry", "destino": "raw_sap.OINV.DocEntry", "descricao": "linha NF → cabeçalho"},
    {"origem": "raw_sap.INV1.ItemCode", "destino": "raw_sap.OITM.ItemCode", "descricao": "linha NF → item"},
    {"origem": "raw_sap.INV1.WhsCode",  "destino": "raw_sap.OWHS.WhsCode", "descricao": "linha NF → depósito"},
    {"origem": "raw_sap.INV1.Usage",    "destino": "raw_sap.OUSG.ID",      "descricao": "uso fiscal linha"},
    {"origem": "raw_sap.INV12.MainUsage", "destino": "raw_sap.OUSG.ID",    "descricao": "uso fiscal cabeçalho"},
    {"origem": "raw_sap.INV6.DocEntry", "destino": "raw_sap.OINV.DocEntry", "descricao": "parcelas → NF saída"},
    {"origem": "raw_sap.INV3.DocEntry", "destino": "raw_sap.OINV.DocEntry", "descricao": "despesas adicionais (frete) → NF saída"},
    {"origem": "raw_sap.INV3.ExpnsCode", "destino": "raw_sap.OEXD.ExpnsCode", "descricao": "código despesa adicional"},
    # Devolução
    {"origem": "raw_sap.ORIN.CardCode", "destino": "raw_sap.OCRD.CardCode", "descricao": "devolução → cliente"},
    {"origem": "raw_sap.ORIN.BPLId",    "destino": "raw_sap.OBPL.BPLId",   "descricao": "devolução → filial"},
    {"origem": "raw_sap.RIN1.DocEntry", "destino": "raw_sap.ORIN.DocEntry", "descricao": "linha devolução → cabeçalho"},
    {"origem": "raw_sap.RIN12.MainUsage", "destino": "raw_sap.OUSG.ID",    "descricao": "uso fiscal cabeçalho devolução"},
    # Orçamento / Pedido
    {"origem": "raw_sap.OQUT.CardCode", "destino": "raw_sap.OCRD.CardCode", "descricao": "orçamento → cliente"},
    {"origem": "raw_sap.QUT1.DocEntry", "destino": "raw_sap.OQUT.DocEntry", "descricao": "linha orçamento → cabeçalho"},
    {"origem": "raw_sap.ORDR.CardCode", "destino": "raw_sap.OCRD.CardCode", "descricao": "pedido → cliente"},
    {"origem": "raw_sap.RDR1.DocEntry", "destino": "raw_sap.ORDR.DocEntry", "descricao": "linha pedido → cabeçalho"},
    # Compras
    {"origem": "raw_sap.OPCH.CardCode", "destino": "raw_sap.OCRD.CardCode", "descricao": "NF entrada → fornecedor"},
    {"origem": "raw_sap.OPCH.BPLId",    "destino": "raw_sap.OBPL.BPLId",   "descricao": "NF entrada → filial"},
    {"origem": "raw_sap.PCH1.DocEntry", "destino": "raw_sap.OPCH.DocEntry", "descricao": "linha NF entrada → cabeçalho"},
    {"origem": "raw_sap.PCH6.DocEntry", "destino": "raw_sap.OPCH.DocEntry", "descricao": "parcelas → NF entrada"},
    # Item (cadastro)
    {"origem": "raw_sap.OITM.U_FAMILIA",    "destino": "raw_sap.@ITEM_FAMILIA.Code",    "descricao": "item → família"},
    {"origem": "raw_sap.OITM.U_CLASSE",     "destino": "raw_sap.@ITEM_CLASSE.Code",     "descricao": "item → classe"},
    {"origem": "raw_sap.OITM.U_SUB_CLASSE", "destino": "raw_sap.@ITEM_SUB_CLASSE.Code", "descricao": "item → subclasse"},
    {"origem": "raw_sap.OITM.FirmCode",     "destino": "raw_sap.OMRC.FirmCode",         "descricao": "item → fabricante"},
    {"origem": "raw_sap.OITM.NCMCode",      "destino": "raw_sap.ONCM.AbsEntry",         "descricao": "item → NCM (classificação fiscal)"},
    {"origem": "raw_sap.INV4.DocEntry",     "destino": "raw_sap.OINV.DocEntry",         "descricao": "imposto por linha → cabeçalho NF saída"},
    # Parceiro
    {"origem": "raw_sap.OCRD.GroupCode", "destino": "raw_sap.OCRG.GroupCode", "descricao": "parceiro → grupo"},
    {"origem": "raw_sap.OCRD.SlpCode",   "destino": "raw_sap.OSLP.SlpCode",   "descricao": "parceiro → vendedor responsável"},
    {"origem": "raw_sap.CRD1.CardCode",  "destino": "raw_sap.OCRD.CardCode",  "descricao": "endereço do parceiro → parceiro (AdresType 'B'=cobrança / 'S'=entrega)"},
    # Depósito / Filial
    {"origem": "raw_sap.OWHS.BPLid",  "destino": "raw_sap.OBPL.BPLId", "descricao": "depósito → filial"},
    {"origem": "raw_sap.OWHS.U_LOJA", "destino": "raw_sap.@LOJAS.Code", "descricao": "depósito → loja"},
    {"origem": "raw_sap.OSLP.U_LOJA", "destino": "raw_sap.@LOJAS.Code", "descricao": "vendedor → loja"},
    # Contábil
    {"origem": "raw_sap.JDT1.TransId",   "destino": "raw_sap.OJDT.TransId",   "descricao": "linha contábil → cabeçalho"},
    {"origem": "raw_sap.JDT1.Account",   "destino": "raw_sap.OACT.AcctCode",  "descricao": "linha contábil → conta"},
    {"origem": "raw_sap.OVPM.CardCode",  "destino": "raw_sap.OCRD.CardCode",  "descricao": "pagamento → parceiro"},
    {"origem": "raw_sap.OVPM.TransId",   "destino": "raw_sap.OJDT.TransId",   "descricao": "pagamento → transação contábil"},
    # ── Mart (chaves canônicas pra BI)
    {"origem": "mart_vendas.fato_vendas.codigo_item",         "destino": "mart_comum.dim_item.codigo_item",            "descricao": "FK star schema"},
    {"origem": "mart_vendas.fato_vendas.codigo_parceiro",     "destino": "mart_comum.dim_parceiro.codigo_parceiro",     "descricao": "FK star schema"},
    {"origem": "mart_vendas.fato_vendas.codigo_funcionario",  "destino": "mart_comum.dim_funcionario.codigo_funcionario", "descricao": "FK star schema"},
    {"origem": "mart_vendas.fato_vendas.codigo_loja",         "destino": "mart_comum.dim_loja.codigo_loja",            "descricao": "FK star schema"},
    {"origem": "mart_vendas.fato_vendas.codigo_deposito",     "destino": "mart_comum.dim_deposito.codigo_deposito",    "descricao": "FK star schema"},
    {"origem": "mart_vendas.fato_vendas.data",                "destino": "mart_comum.dim_data.data",                   "descricao": "FK star schema"},
    {"origem": "mart_compras.fato_compras.codigo_item",          "destino": "mart_comum.dim_item.codigo_item",            "descricao": "FK star schema"},
    {"origem": "mart_compras.fato_compras.codigo_parceiro",      "destino": "mart_comum.dim_parceiro.codigo_parceiro",     "descricao": "FK star schema (fornecedor)"},
    {"origem": "mart_compras.fato_compras.codigo_loja",          "destino": "mart_comum.dim_loja.codigo_loja",            "descricao": "FK star schema"},
    {"origem": "mart_compras.fato_compras.codigo_deposito",      "destino": "mart_comum.dim_deposito.codigo_deposito",    "descricao": "FK star schema"},
    {"origem": "mart_compras.fato_compras.data_competencia",     "destino": "mart_comum.dim_data.data",                   "descricao": "FK star schema (data do documento, o mês da compra)"},
    {"origem": "mart_compras.fato_compras.data_emissao",         "destino": "mart_comum.dim_data.data",                   "descricao": "FK star schema"},
    {"origem": "mart_compras.fato_compras.codigo_compra_ordem",  "destino": "mart_comum.dim_compra_ordem.codigo_compra_ordem", "descricao": "FK star schema (CO da linha; NULL fora da lista)"},
    {"origem": "mart_compras.fato_compras.codigo_centro_custo",  "destino": "mart_comum.dim_centro_custo.codigo_centro_custo", "descricao": "FK star schema (CC da linha; NULL fora da lista)"},
    {"origem": "mart_compras.wide_custo_vs_preco_compra.codigo_item",       "destino": "mart_comum.dim_item.codigo_item",            "descricao": "FK star schema"},
    {"origem": "mart_compras.wide_custo_vs_preco_compra.codigo_fornecedor", "destino": "mart_comum.dim_parceiro.codigo_parceiro",     "descricao": "FK star schema (fornecedor)"},
    {"origem": "mart_vendas.fato_vendas.numero_lista_preco",  "destino": "mart_comum.dim_lista_preco.numero_lista_preco", "descricao": "FK star schema (UDF U_LISTA; NULL pré-jul/2026)"},
    {"origem": "mart_comum.wide_precos_lista.codigo_item",           "destino": "mart_comum.dim_item.codigo_item",               "descricao": "FK star schema"},
    {"origem": "mart_comum.wide_precos_lista.numero_lista_preco",    "destino": "mart_comum.dim_lista_preco.numero_lista_preco", "descricao": "FK star schema"},
    {"origem": "mart_comum.wide_precos_lista.codigo_loja",           "destino": "mart_comum.dim_loja.codigo_loja",               "descricao": "FK star schema (loja da última venda)"},
    {"origem": "mart_financeiro.fato_lancamentos_contabeis.id_filial",       "destino": "mart_comum.dim_filial.id_filial",            "descricao": "FK star schema"},
    {"origem": "mart_financeiro.fato_lancamentos_contabeis.conta_contabil",  "destino": "mart_comum.dim_plano_contas.codigo_conta",   "descricao": "FK star schema"},
    {"origem": "mart_financeiro.fato_lancamentos_contabeis.data",            "destino": "mart_comum.dim_data.data",                   "descricao": "FK star schema"},
    {"origem": "mart_financeiro.fato_lancamentos_contabeis.codigo_compra_ordem", "destino": "mart_comum.dim_compra_ordem.codigo_compra_ordem", "descricao": "FK star schema (CO da linha; NULL fora da lista)"},
    {"origem": "mart_financeiro.fato_lancamentos_contabeis.codigo_centro_custo", "destino": "mart_comum.dim_centro_custo.codigo_centro_custo", "descricao": "FK star schema (CC da linha; NULL fora da lista)"},
    {"origem": "mart_financeiro.wide_despesas.codigo_compra_ordem",           "destino": "mart_comum.dim_compra_ordem.codigo_compra_ordem", "descricao": "FK star schema (CO da linha)"},
    {"origem": "mart_financeiro.wide_despesas.codigo_centro_custo",           "destino": "mart_comum.dim_centro_custo.codigo_centro_custo", "descricao": "FK star schema (CC da linha)"},
    {"origem": "mart_vendas.fato_metas.codigo_funcionario",   "destino": "mart_comum.dim_funcionario.codigo_funcionario", "descricao": "FK star schema"},
    {"origem": "mart_vendas.fato_metas.data",                 "destino": "mart_comum.dim_data.data",                   "descricao": "FK star schema"},
    {"origem": "mart_fiscal.fato_nf_saida.codigo_item",       "destino": "mart_comum.dim_item.codigo_item",            "descricao": "FK star schema"},
    {"origem": "mart_fiscal.fato_nf_saida.codigo_parceiro",   "destino": "mart_comum.dim_parceiro.codigo_parceiro",     "descricao": "FK star schema (cliente)"},
    {"origem": "mart_fiscal.fato_nf_saida.id_filial",         "destino": "mart_comum.dim_filial.id_filial",            "descricao": "FK star schema"},
    {"origem": "mart_fiscal.fato_nf_saida.data",              "destino": "mart_comum.dim_data.data",                   "descricao": "FK star schema (data de emissão)"},
    # ── RH (vagas). Sem joins dimensionais ainda — só a data; recrutador/gestor →
    # dim_funcionario e local/unidade → loja/filial ficam para a fase 2.
    {"origem": "mart_rh.wide_vagas.data_abertura",            "destino": "mart_comum.dim_data.data",                   "descricao": "FK star schema (data de abertura da vaga)"},
]
