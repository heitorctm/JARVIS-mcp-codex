#!/usr/bin/env python3
"""Glossário de regras canônicas de negócio do DW (dado puro, curado).

Espelho CONCISO das regras que governam o consumo correto das marts — as mesmas
que os modelos dbt aplicam e que a documentação (schema.yml / _overview.md) detalha.
Existe para que clientes MCP SEM o KB do Copilot injetado (Claude, n8n) também
recebam o contexto canônico, evitando que a LLM reinvente fórmula/filtro e erre.

⚠️ É um espelho curado: a FONTE da verdade é o dbt (modelo/coluna citada em `fonte`).
Mantenha curto e atualize junto da doc do dbt — não deixe divergir. Consumido pela
tool glossario_negocio.
"""
from typing import Dict, Any

GLOSSARIO_NEGOCIO: Dict[str, Dict[str, Any]] = {
    "vab": {
        "titulo": "Curva VAB (análise de vendas por tipo de produto)",
        "regra": (
            "4 grupos por tipo de produto, materializados na coluna mart_comum.dim_item.grupo_vab "
            "(não reclassifique itens por nome na consulta — agrupe por essa coluna):\n"
            "  • 'grupo 1 - placa st': placas de gesso standard (nome_classe '1.1. placas' E "
            "nome_sub_classe contém 'standart'), exceto performa. NÃO inclui portas (a subclasse "
            "'7.1.1. standart' de esquadrias fica fora pelo guard de classe).\n"
            "  • 'grupo 2 - demais placas': resto das placas de gesso (RU, RF, glasroc, gyptone, "
            "performa, subclasse nula). Cimentícia e OSB NÃO são placas de gesso → grupo 4.\n"
            "  • 'grupo 3 - perfis': perfis drywall (classe '1.2. perfil') + perfis steel frame "
            "(classe '2.1. perfil') — ancorado na classe, não na família 'steel frame' (que traria "
            "placa/acabamento).\n"
            "  • 'grupo 4 - outros': todo o resto.\n"
            "O recorte varejo/atacado de uma análise VAB sai de fato_vendas.kit_carga, NÃO da dimensão."
        ),
        "fonte": "mart_comum.dim_item.grupo_vab (macro classificar_grupo_vab no dbt)",
    },
    "filtros_bi": {
        "titulo": "Filtros canônicos do BI (vendas)",
        "regra": (
            "As marts (mart_*) já aplicam os filtros do BI; os int_* preservam tudo. Em vendas:\n"
            "  • Uso fiscal de venda (whitelist na LINHA): id_uso IN (9,10,20,22,37,46,56). "
            "Devolução usa id_uso_principal = 24 (cabeçalho).\n"
            "  • Intercompany: parceiro do grupo 111 é EXCLUÍDO do BI, exceto filial 9.\n"
            "  • Visibilidade do parceiro: parceiro_aparecer_bi = 'sim'. "
            "documento_aparecer_bi = 'sim' é override global que fura todos os filtros.\n"
            "  • Cancelado NÃO é filtro: a NF e seu estorno entram ambos, compensando via sinal "
            "(ver tópico 'sinais').\n"
            "  • EXCEÇÃO — mart_vendas.fato_comissoes NÃO aplica a whitelist fiscal nem o corte de "
            "intercompany: só MARCA intercompany na coluna eh_intercompany ('sim'/'nao'; regra do "
            "faturamento: grupo 111, exceto filial 9, exceto o override documento_aparecer_bi = "
            "'sim'). Para comissão devida, filtre eh_intercompany = 'nao' (a tool "
            "relatorio_comissoes já filtra)."
        ),
        "fonte": "macros/filtros_bi.sql; mart_vendas.fato_vendas (e fato_comissoes, a exceção)",
    },
    "sinais": {
        "titulo": "Sinal de venda/devolução (já vem líquido)",
        "regra": (
            "Em mart_vendas.fato_vendas a métrica total_linha JÁ vem com sinal: NF +1, estorno e "
            "devolução −1. Então SUM(total_linha) entrega vendas LÍQUIDAS direto, sem CASE no "
            "consumo — não reinvente esse cálculo. Em mart_compras.fato_compras é análogo: NF de "
            "compra +1 e devolução (ORPC) com sinal −1."
        ),
        "fonte": "mart_vendas.fato_vendas.total_linha; mart_compras.fato_compras",
    },
    "placeholders": {
        "titulo": "Custo de lista 178 é placeholder na maioria (estoque)",
        "regra": (
            "A var lista_preco_atual (hoje 178) é o CUSTO XML, não preço de venda, e é dominada por "
            "placeholders (0 ou 1,00) — hoje ~82% das linhas de fato_estoque. Por isso a tabela tem "
            "a flag custo_xml_confiavel ('sim'/'nao'): filtre por 'sim' antes de somar "
            "valor_estoque_a_custo_xml, senão o agregado fica subavaliado. (Trio renomeado em "
            "jul/2026 — os nomes antigos preco_lista/valor_estoque_a_preco_lista/preco_lista_confiavel "
            "diziam 'preço' para o que é CUSTO.)"
        ),
        "fonte": "mart_estoque.fato_estoque.custo_xml_unitario / custo_xml_confiavel",
    },
    "estoque_saude": {
        "titulo": "Saúde do estoque — farol, cobertura, giro e sentinelas",
        "regra": (
            "Para saídas físicas consulte estoque_movimentacao. Para saldos passados consulte historicos.\n"
            "mart_estoque.fato_estoque é a posição ATUAL, grão item×depósito. NUNCA some "
            "depósitos (cada um tem giro próprio). A saúde é medida por COBERTURA, não por giro:\n"
            "  • giro_30d/60d/90d são ~97% NULL (só calculados onde há base) — prefira "
            "cobertura_dias_30d/60d/90d (a de 90d é a oficial).\n"
            "  • cobertura_dias tem SENTINELAS que não são dias reais: 0 = sem estoque (ruptura); "
            "999 = tem estoque mas sem saída na janela (parado). Não trate 999 como '999 dias'.\n"
            "  • farol_cobertura é o rótulo pronto da cobertura_dias_90d (use, não recalcule): "
            "'sem giro' (sem venda em 90d, ~97% das linhas — filtre fora ao analisar), 'sobre-estoque' "
            "(>20 dias, excesso/capital parado — NÃO é 'ok'), 'controlado' (2-20, saudável), "
            "'ponto de pedir' (0,1-2, repor), 'critico' (<0,1, ruptura iminente).\n"
            "  • curva_abc vem em minúscula (a/b/c); sem curva no cadastro = 'sem classificacao' "
            "(~87% das posições), nunca NULL. É atributo do item — não muda por giro.\n"
            "  • lead_time_dias é efetivo (override planilha -> U_LEAD_TIME -> 7 padrão); ~88% usa o "
            "default 7, então estoque_ressuprimento herda imprecisão — sinalize.\n"
            "Capital parado / valor de estoque em R$ = SUM(valor_estoque_a_custo_xml) com "
            "custo_xml_confiavel='sim' (ver tópico placeholders)."
        ),
        "fonte": "mart_estoque.fato_estoque (farol_cobertura / cobertura_dias_90d)",
    },
    "estoque_movimentacao": {
        "titulo": "Entradas e saídas físicas de material por item e depósito",
        "regra": (
            "Use executar_select em mart_estoque.fato_movimentacao_estoque. Cada numero_transacao "
            "identifica um movimento do SAP. Filtre data_movimento e agrupe por codigo_item, "
            "unidade_medida, codigo_deposito e categoria_movimento. Para saídas brutas use "
            "SUM(quantidade_saida). Para variação líquida use SUM(variacao_fisica), entrada menos "
            "saída, incluindo estornos. Lançamentos só de valor têm ambas as quantidades zeradas. "
            "Separe transferências internas (categoria_movimento='transferencia') das vendas. "
            "Uma queda do saldo entre duas observações pode esconder entradas e saídas no intervalo."
        ),
        "fonte": "mart_estoque.fato_movimentacao_estoque",
    },
    "historicos": {
        "titulo": "Posição observada em uma data de corte e evolução de cadastros, preços e carteiras",
        "regra": (
            "Confira a view com descrever_tabela(incluir_amostra=false). Use só os dados autorizados "
            "e necessários. Cada histórico começa na primeira captura. Mudanças tardias aparecem "
            "quando detectadas e estados intermediários podem faltar. Antes de somar ou juntar, "
            "filtre cada histórico pelo mesmo instante @corte (horário de Brasília no SQL Server) "
            "com observado_desde <= @corte AND (observado_ate > @corte OR observado_ate IS NULL).\n"
            "• mart_estoque.historico_estoque guarda saldos por item e depósito, inclusive reservas.\n"
            "• mart_vendas.historico_pedidos_venda e mart_compras.historico_pedidos_compra guardam "
            "doc_entry e numero_linha, inclusive em cancelamentos. Verifique cancelado, status_documento, "
            "status_linha e quantidade_aberto. Queda de saldo por si só não comprova atendimento.\n"
            "• mart_vendas.historico_orcamentos guarda o cabeçalho. Considere data_validade além "
            "do status. Some total_documento_sap uma vez por doc_entry, antes de cruzar com itens.\n"
            "• mart_financeiro.historico_carteira_parcelas exige separar lado_financeiro='pagar' "
            "de lado_financeiro='receber'. Para pagamentos ou recebimentos use as fatos de baixas.\n"
            "• mart_comum.historico_item e mart_comum.historico_parceiro guardam atributos cadastrais. "
            "mart_comum.historico_precos_lista traz preço por item e lista, exceto a lista XML 178. "
            "mart_comum.historico_lista_preco traz numero_lista_base e fator_bdi por lista."
        ),
        "fonte": "Views historico_* em mart_estoque, mart_vendas, mart_compras, mart_financeiro e mart_comum",
    },
    "estoque_posicao_diaria": {
        "titulo": "Posição diária de VALOR do estoque por depósito (retroativa)",
        "regra": (
            "mart_estoque.fato_posicao_estoque_diaria responde 'quanto de valor eu tinha no estoque "
            "[do depósito X] em [data]?'. Grão data×depósito, série contínua desde 2023 (todo dia de "
            "calendário; dias sem movimento herdam o saldo anterior). Consulte via executar_select — "
            "não há tool dedicada. Coluna principal: valor_estoque_fim_dia.\n"
            "  • DUAS colunas de valor sobre a MESMA quantidade: valor_estoque_fim_dia = qtd × CUSTO XML "
            "(lista 178, a MESMA base da fato_estoque.valor_estoque_a_custo_xml — ordem do PO 07/08/2026, "
            "antes era a lista de custo 1); valor_estoque_fim_dia_custo_sap = qtd × CUSTO MÉDIO móvel do SAP "
            "POR DEPÓSITO (o mesmo do razão/contábil — o SAP mantém custo médio por depósito, não global). "
            "Ambas a preço CONSTANTE atual. ⚠️ A lista 178 é ~82% PLACEHOLDER (0/1,00): item placeholder vale "
            "~0 (qtd_itens_sem_preco mede a cobertura). ⚠️ As duas colunas NÃO reconciliam entre si (bases "
            "diferentes: custo XML 178 x custo médio SAP; dep. 02 em 06/08 = ~R$2,48mi custo XML cru x ~R$2,35mi "
            "custo SAP = o valor do SAP). Use custo_sap p/ conversa com contabilidade/razão; custo XML p/ "
            "alinhar com a fato_estoque. Nunca as cruze.\n"
            "  • Como é preço constante, um reajuste de custo revaloriza a série histórica inteira no "
            "próximo rebuild (comparação entre datas reflete só variação de QUANTIDADE).\n"
            "  • Fluxo do dia: valor_entradas/valor_saidas + decomposição valor_mov_* por categoria "
            "(venda, compra, transferencia_entrada/saida, entrada/saida_manual, ajuste, etc.). "
            "Transferência entre depósitos move valor entre depósitos (soma ~0 na rede da empresa).\n"
            "  • Posição de HOJE (dia corrente) NÃO está aqui (corte data < hoje) — use fato_estoque.\n"
            "  • UNIVERSO: só itens ESTOCÁVEIS (eh_estocavel='sim' = OITM.InvntItem='Y' — regra de "
            "negócio, 07/08/2026; mesmo universo da fato_estoque). Item não estocável não entra no valor.\n"
            "  • qtd_itens_sem_preco = itens movimentados no dia sem preço na lista 1 (valem 0; a lista cobre ~99% da qtd)."
        ),
        "fonte": "mart_estoque.fato_posicao_estoque_diaria.valor_estoque_fim_dia",
    },
    "precos_lista": {
        "titulo": "Preço tabelado por item×lista (catálogo + BDI + praticado)",
        "regra": (
            "Para mudanças de preço, lista base ou BDI ao longo do tempo consulte historicos.\n"
            "O preço TABELADO de cada item em cada lista de preço vive em "
            "mart_comum.wide_precos_lista (grão item×lista, ~197 mil pares; só itens válidos com "
            "preco_lista > 0). Pergunta tipo 'lista de preços da tabela 21' = "
            "SELECT ... WHERE numero_lista_preco = 21. Três preços lado a lado:\n"
            "  • preco_lista — o tabelado gravado no SAP (ITM1);\n"
            "  • preco_ideal_bdi — o que deveria ser pela derivação: preço do item na lista BASE × "
            "fator_bdi da lista (NULL quando fator_bdi_confiavel='nao' — fator 99 é sentinela);\n"
            "  • ultimo_preco_venda — o praticado na última NF com aquela lista (com data_ultima_venda "
            "e loja). ESPARSO: a lista da venda (UDF U_LISTA) é NULL no histórico pré-jul/2026.\n"
            "fator_bdi_efetivo (tabelado ÷ base) ao lado do fator_bdi cadastrado denuncia override "
            "manual por item; desvio_bdi_percentual e desvio_tabela_percentual medem os gaps. "
            "CUIDADO: preço 0/1,00 na lista BASE é placeholder (comum nas listas de custo, ex. 178 = "
            "custo XML, que NÃO é preço de venda) e contamina fator efetivo/desvios — olhe "
            "preco_lista_base junto. Metadados da lista (nome, base, fator) na mart_comum.dim_lista_preco; "
            "a lista que precificou cada venda está em fato_vendas.numero_lista_preco."
        ),
        "fonte": "mart_comum.wide_precos_lista; mart_comum.dim_lista_preco",
    },
    "contas_a_receber": {
        "titulo": "Contas a receber — saldo correto, bruto × líquido, motivo do fechamento",
        "regra": (
            "A posição a receber vive em mart_financeiro.fato_contas_a_receber (grão PARCELA, "
            "5 tipos com sinal: nf +1, credito/NC −1, adiantamento_cliente +1, "
            "recebimento_nao_aplicado ±, lancamento_razao ±). DUAS visões via classe_titulo: "
            "BRUTO (o que cobrar) = WHERE classe_titulo='divida'; LÍQUIDO (posição correta, "
            "reconciliável com o razão) = tudo. Em-aberto = status_parcela='aberto'. "
            "saldo_aberto já vem com sinal e piso 0 — SUM direto. O baixado vem do PaidToDate "
            "do SAP (dinheiro + NC/adiantamento aplicados por reconciliação) — NUNCA recalcule "
            "saldo por OINV.DocStatus/PaidSys (stale) nem por INV6.Paid (não vê NC aplicada). "
            "motivo_fechamento explica POR QUE cada parcela fechou (12 classes — devolução e "
            "encontro de contas NÃO são dinheiro); valor_baixado_dinheiro é só a parte em "
            "dinheiro aplicada direta. suspeita_cancelamento='sim' = quarentena transitória "
            "(NF cancelada no SAP que o espelho ainda não viu). Aging: dias_atraso/faixa_aging "
            "— em classe credito_cliente leia como IDADE do crédito. O que entrou/baixou vive "
            "em fato_baixas_contas_a_receber (ponte id_parcela_baixada; origem_baixa separa "
            "dinheiro de encontro de contas — NUNCA some os dois como 'entrada de caixa')."
        ),
        "fonte": "mart_financeiro.fato_contas_a_receber; mart_financeiro.fato_baixas_contas_a_receber",
    },
    "contas_a_pagar": {
        "titulo": "Contas a pagar — saldo correto, bruto × líquido, motivo do fechamento",
        "regra": (
            "A posição a pagar vive em mart_financeiro.fato_contas_a_pagar (grão PARCELA, 6 tipos "
            "com sinal: nf +1, credito/devolução −1, adiantamento +1, pre_lancamento +1, "
            "pagamento_nao_aplicado ±natureza, lancamento_razao ±). DUAS visões via classe_titulo: "
            "BRUTO (o que devemos) = WHERE classe_titulo='divida'; LÍQUIDO (posição correta, "
            "reconciliável com o razão) = tudo. Em-aberto = status_parcela='aberto'. saldo_aberto já "
            "vem com sinal e piso — SUM direto. O baixado vem do PaidToDate da parcela (PCH6/RPC6/DPO6, "
            "full_reload horário) — NUNCA o Paid (68 parcelas fechadas-vivas com baixado errado / "
            "R$1,5mi). O legado inflava o aberto em +R$54,4mi/+43,9% (faltavam os créditos, o on-account "
            "e o razão, e somava a devolução ao passivo). motivo_fechamento (13 classes) + data_fechamento; "
            "valor_baixado_dinheiro é só a parte em dinheiro. CNPJ do fornecedor = COALESCE(CRD7, Password) "
            "(regra INVERTIDA vs o receber). Flags eh_intercompany (grupos 111/119) / eh_conta_intercompany "
            "(DebPayAcct='2.1.2.01.002'). O que pagou/baixou vive em fato_baixas_contas_a_pagar. Âncora: "
            "SUM(saldo_aberto) ≈ razão nas contas de fornecedor 2.1.2.01.001/002/003/006."
        ),
        "fonte": "mart_financeiro.fato_contas_a_pagar; mart_financeiro.fato_baixas_contas_a_pagar",
    },
    "despesas": {
        "titulo": "Despesa por loja / centro de custo / compra ordem (wide_despesas + tool relatorio_despesas)",
        "regra": (
            "A despesa vive em mart_financeiro.wide_despesas, JÁ FILTRADA a despesa (linha de "
            "serviço OU conta de natureza 'despesa'), grão = linha do documento; métrica somável "
            "= valor (sinal aplicado — devolução abate). DOIS braços via tipo_registro, com "
            "semântica MISTA — nunca reconciliar um com o outro: 'nota' = linha de NF de compra/"
            "serviço (tem loja = U_Loja da NF, ~91% preenchido) e 'sem_nota' = "
            "linha do razão sem NF de compra (juros, tarifas, JE — SEM loja por natureza; "
            "centro de custo e compra ordem existem). A data é a do documento (TaxDate) nos dois "
            "braços, a mesma da DRE por loja — exceto a linha de acordo judicial ou IPTU da NF de entrada com parcelas vencendo em "
            "mais de um mês (13/11/2026; só essas contas desde 17/11/2026), repartida pelo mês do VENCIMENTO de cada parcela, "
            "proporcional ao valor da parcela: grão (id_origem, numero_linha, numero_parcela), "
            "numero_parcela = -1 na linha inteira, data = vencimento e data_documento = TaxDate. "
            "Conte linhas da nota com DISTINCT (id_origem, numero_linha), nunca COUNT(*). "
            "Despesa POR LOJA = braço 'nota' apenas; a soma das lojas é "
            "MENOR que a despesa total da empresa (sem_nota + notas sem loja ficam fora — diga "
            "isso ao responder). Aqui a loja é a que EMITIU a nota (U_Loja); na DRE por loja "
            "(verbete dre_loja) a despesa pertence à loja da COMPRA ORDEM da linha — a "
            "'despesa da loja' da wide e a da DRE diferem por construção; para o resultado da "
            "loja, use a DRE. 'Despesa OPERACIONAL por loja' = categoria_despesa='operacional' "
            "(a categoria separa financeira/pessoal/tributária/outras da conta). Centro de custo "
            "(codigo_centro_custo, CC_*, dimensão 2 do SAP) e compra ordem (codigo_compra_ordem, "
            "CO_*, dimensão 1) são POR LINHA, preenchidos pelo operador e em rampa de adoção desde "
            "ago/2026; só valem os 15 CC e 51 CO da lista oficial (fora dela = NULL) e nada é "
            "inferido da loja. Uma CO pode contribuir para mais de um CC: agrupe pelo par, nunca "
            "derive o CC da CO. Relatório pronto por "
            "loja (KPIs, previsto × realizado do mês e nota a nota): tool relatorio_despesas. "
            "O PREVISTO de um mês é a média móvel dos 3 meses FECHADOS anteriores a ele (aberta "
            "em recorrente = par fornecedor×conta presente nos 3 + variável = resto) — é sempre "
            "do próprio mês pedido, nunca do seguinte: só a base que o antecede o prevê."
        ),
        "fonte": "mart_financeiro.wide_despesas (tool relatorio_despesas); mart_comum.dim_centro_custo; mart_comum.dim_compra_ordem",
    },
    "dre_loja": {
        "titulo": "DRE gerencial da Fast (fato_dre_lojas + drill fato_dre_lojas_detalhe), classificada por compra ordem e centro de custo",
        "regra": (
            "A DRE oficial mensal vive em mart_financeiro.fato_dre_lojas, grão (competencia, "
            "codigo_loja, kit_carga, conta_contabil, linha_dre, codigo_compra_ordem, "
            "codigo_centro_custo); valor = crédito − débito (receita positiva; dedução, CMV e "
            "despesa negativos — a soma tem o sinal do lucro). Some por grupo_dre: "
            "'receita_liquida' + 'custo_mercadorias_vendidas' + 'outras_receitas_operacionais' = "
            "lucro bruto; 'custos_diretos_comercio' "
            "(4.1.*), 'despesas_operacionais' (4.2.1.*) e 'outras_despesas' completam o resultado. "
            "Desde 10/12/2026 (regra do usuário) o FRETE (3.1.4.01.003) e a BONIFICAÇÃO "
            "(3.1.4.01.005), o item 3.1.4 do plano, estão no grupo 'outras_receitas_operacionais', "
            "um bloco próprio entre o CMV e o lucro bruto: somam no lucro bruto e NÃO na receita "
            "líquida (de 04/12 a 10/12/2026 estiveram no grupo 'receita_liquida'; a receita "
            "líquida publicada nesse intervalo não bate por construção, e o resultado é o mesmo). "
            "CLASSIFICAÇÃO (19/11/2026, regra do usuário): TODA linha tem uma compra ordem (CO) e "
            "um centro de custo (CC), nunca nulos — 'SEM_CO'/'SEM_CC' = sem preenchimento. É por "
            "eles que se segrega a DRE (não existe mais a coluna recorte). RECEITA, pelo canal da "
            "nota: varejo = a CO de receita da loja que faturou (mart_comum.dim_compra_ordem, "
            "eh_co_receita_loja = 'sim') com CC_DLJ; obras (lojas 37, 38, 41 e a 49 até "
            "out/2026) = a CO da loja com CC_OBR; atacado (kit atacado nas demais lojas) = CO_ATA "
            "(CO_TEL na televendas, loja 23) com CC_ATA; franquias (lojas 07 e 45) = CO_FRANQ com "
            "CC_FRQ; Paraguai (loja 50) = CO_PRG com CC_PRG. Loja sem CO de receita na dim fica "
            "'SEM_CO' (a 16, jan-jun/2026). O CMV herda a CO e o CC da nota. BONIFICAÇÃO (conta "
            "3.1.4.01.005): de 10/2026 em diante é SÓ o LANÇAMENTO MANUAL nessa conta, com a CO e "
            "o CC lançados em cada linha (a loja é a da CO, sem kit; o pagamento a fornecedor "
            "que credita a mesma conta NÃO entra na DRE; mês sem lançamento manual fica zerado "
            "até o financeiro lançar); até 09/2026 é ESTIMADA (percentual × receita das classes de "
            "bonificação, com a CO e o CC da nota e a base em valor_base_estimativa). "
            "DEDUÇÕES LANÇADAS PELO FINANCEIRO (03/12/2026), no grupo receita_liquida, lidas da "
            "LINHA do razão com a CO e o CC dela (a loja é a da CO, sem kit), desde 01/2026: linha "
            "'estorno_receita' = conta 3.1.2.01.003, SÓ o lançamento manual (o recibo que debita a "
            "conta fica fora; vem sem CO e sem CC, em 'SEM_CO'/'SEM_CC'); linha "
            "'imposto_sobre_venda' = ICMS 3.1.2.03.001, COFINS 3.1.2.03.002 e PIS 3.1.2.03.003, SÓ "
            "a NF de entrada (a guia de recolhimento) e o lançamento manual. O imposto destacado "
            "em cada nota de venda, entrega e devolução NÃO entra na DRE, nem a guia ainda em "
            "esboço. As quatro contas aparecem em todo mês, zeradas quando não há lançamento. "
            "DESPESA: a CO e o CC da LINHA (na NF de entrada e no esboço, a correção de CO/CC do "
            "cabeçalho, quando preenchida, vale no lugar); a CO decide a loja (codigo_loja = "
            "codigo_loja_dre da CO de atribuicao_dre 'loja'; CO de atacado, de setor, não mapeada, "
            "fora da lista ou sem CO = codigo_loja NULL, 'fora das lojas'); o CC é só filtro. "
            "Assim, 'a DRE da Bonsucesso' = as linhas com a CO dela (CO_BON): o varejo que ela "
            "faturou e a despesa lançada na CO_BON; o atacado que ela faturou está na CO_ATA. Loja "
            "com mais de uma CO (a 11: CO_FDS e CO_BA) = as duas. codigo_loja continua na fato "
            "(na receita, a loja que faturou, inclusive o atacado dela) e kit_carga também, mas "
            "o recorte gerencial é CO × CC. FORA DA DRE (ficam no int, com situacao própria): "
            "a fábrica (CC_FAB, CO_FAB, CO_MAX, CO_CCN e a loja 49 de nov/2026 em diante, com "
            "CMV e bonificação), nota de receita sem kit, intercompany, nota de teste (chamado "
            "SULTS com 'teste'), conta de compensação, esboço recusado na alçada, nota de compra "
            "cancelada, lançamento manual ESTORNADO e o estorno dele, em qualquer mês — na "
            "despesa, na bonificação e nas deduções lançadas (10/12/2026: o que foi estornado não "
            "aparece, nem o valor original nem a contrapartida; o razão segue com os dois) "
            "e as contas fora da DRE (descontos concedidos, "
            "desconto condicionado, arredondamento, taxa CSC). A DESPESA é a cópia do relatório "
            "'DRE por linha' do SAP: a linha da NF de entrada ativa, o ESBOÇO de NF ainda não "
            "lançado e o lançamento manual, nas contas de despesa do plano, sem lista fechada e "
            "SEM rateio. Linhas CALCULADAS (eh_estimativa = 'sim'), nunca comparar com o "
            "balancete: CMV = quantidade × preço ÷ margem (U_MARGEM) das NFs da receita (linha "
            "sem margem não entra — a cobertura do CMV mede isso) e a bonificação estimada (até "
            "09/2026). A doação/brinde "
            "(uso 12) é venda normal na DRE (a fato_vendas não a conta): comparando, a receita "
            "bruta da DRE fica acima do faturamento pelas doações e abaixo pelo desconto de "
            "cabeçalho das notas. A devolução sem NF de origem na linha vai para a NF que ela "
            "referencia; sem ela, para a própria devolução. Competência = mês da data do "
            "documento (TaxDate); pisos: receita/CMV/frete/bonificação/deduções lançadas desde 01/2026, despesa "
            "desde 08/2026 (antes do piso a linha não existe). EXCEÇÃO: a linha de acordo "
            "judicial ou IPTU da NF de entrada com parcelas vencendo em mais de um mês cai no mês "
            "do VENCIMENTO de cada parcela (parcela a vencer cria mês futuro, só com essa "
            "despesa — não é previsão). No LANÇAMENTO MANUAL vale a data do documento de cada "
            "LINHA: o financeiro corrige o mês de uma despesa com um lançamento na conta da "
            "nota, crédito datado no mês da nota (anula) e débito no mês certo (leva) — a nota "
            "segue no detalhe, e as três linhas juntas dão a despesa no mês certo. Fato e detalhe reconstruídos 1×/dia às 06:00: o mês "
            "corrente é parcial e mês fechado muda (esboço vira NF, NF cancelada sai). DRILL: "
            "fato_dre_lojas_detalhe (origem 'receita' = linha do razão → NF que atribui; 'cmv' = "
            "linha de nota com o memorial; 'despesa' = linha do documento, com tipo, número, "
            "datas, parceiro, nomes de CO/CC, loja emissora em codigo_loja_emissora e a regra em "
            "regra_atribuicao); 'valor' é a única medida somável e, somado por (competencia, "
            "codigo_loja, kit_carga, codigo_compra_ordem, codigo_centro_custo, linha_dre, "
            "conta_contabil), reconstrói a fato; a bonificação lançada na conta tem o braço "
            "'bonificacao' (o lançamento manual, com parceiro, CO e CC) e a estimada "
            "não tem drill; as deduções lançadas têm o braço 'deducao' (a NF de entrada da guia, "
            "com o fornecedor, ou o lançamento manual); na NF repartida há "
            "uma linha por parcela (numero_parcela; valor_linha_documento é memorial, nunca "
            "somar). RATEIOS (10/12/2026): o custo de gerência que o financeiro divide pelas "
            "unidades é digitado à mão no SAP e fica numa tabela À PARTE, "
            "mart_financeiro.fato_dre_rateios (1 linha por linha digitada: nome_rateio, "
            "codigo_compra_ordem, codigo_centro_custo, tipo_rateio, mes_competencia, valor, "
            "situacao) — NÃO está na fato_dre_lojas nem no detalhe. Só entram na DRE as linhas "
            "com situacao = 'atribuida' (os tipos 'rateio csc', 'rateio japeri' e 'rateio "
            "gerencia comercial'). O valor é POSITIVO (o custo que a unidade recebe): no "
            "resultado ele SUBTRAI. mes_competencia é só o mês (1 a 12), SEM ano: compare com "
            "MONTH(competencia). A tool relatorio_dre_loja já traz o rateio num bloco próprio, "
            "'Rateios', depois de 'Outras despesas', e os totais do retorno (despesa_total, "
            "resultado, por_compra_ordem e por_centro_custo) já o incluem; totais.rateios é só "
            "ele, e outras_despesas não o inclui. RELATÓRIO PRONTO: tool "
            "relatorio_dre_loja(competencia) — a DRE COMPLETA do "
            "mês num HTML entregue por link, com o demonstrativo colapsável, o drill até o "
            "documento e dois filtros na própria página, compra ordem e centro de custo (a linha "
            "aparece se a CO E o CC dela estão marcados; os números da página seguem os filtros; "
            "cada lista mostra só as opções com valor no que está marcado na outra), e a caixa "
            "'Mostrar rateios', que, desmarcada, tira o bloco dos rateios e o valor dele da "
            "despesa, do resultado e das tabelas por CO e por CC. "
            "Não há parâmetro de loja, CO ou CC: para 'como foi a Bonsucesso', use a linha CO_BON "
            "de por_compra_ordem do retorno e mande o link, dizendo que dá para filtrar a CO na "
            "página. Os números do retorno (totais, por_compra_ordem, por_centro_custo) são da "
            "DRE inteira e não mudam com os filtros. Por SQL (competencia = o 1º dia do mês): "
            "resultado de uma CO = SUM(valor) da fato com codigo_compra_ordem = a CO, MENOS o "
            "SUM(valor) da fato_dre_rateios da mesma CO com mes_competencia = o mês e situacao = "
            "'atribuida' (a fato_dre_lojas sozinha não tem o rateio); despesa de "
            "um CC = fato com codigo_centro_custo = o CC e grupo_dre nos três grupos de despesa; "
            "a decisão de cada CO (atribuicao_dre 'loja', 'atacado', 'setor', 'fora da dre' ou "
            "'nao mapeada'; codigo_loja_dre; eh_co_receita_loja) em mart_comum.dim_compra_ordem. "
            "O razão (fato_lancamentos_contabeis) não tem os esboços nem "
            "o CMV calculado: não compare os dois como se fossem a mesma medida. A série "
            "publicada antes de 19/11/2026 (por loja e recorte) não bate por construção."
        ),
        "fonte": "mart_financeiro.fato_dre_lojas; mart_financeiro.fato_dre_lojas_detalhe; mart_financeiro.fato_dre_rateios; mart_comum.dim_compra_ordem; mart_comum.dim_centro_custo; mart_comum.dim_loja; tool relatorio_dre_loja",
    },
    "posicao_cliente": {
        "titulo": "Quanto o cliente X está devendo? (cabeçalho pronto)",
        "regra": (
            "Use mart_financeiro.wide_posicao_clientes (1 linha por cliente): total_devido "
            "(bruto), total_vencido e faixas de aging (só dívida), total_creditos POR ORIGEM "
            "(NC / dinheiro recebido sem NF / razão — crédito do cliente é dívida NOSSA com "
            "ele), saldo_liquido (pode ser NEGATIVO — cliente só com créditos), "
            "credito_cobre_vencido (não acionar cobrança sem aplicar o crédito) e "
            "proxima_parcela_vence_em. Detalhe NF a NF: fato_contas_a_receber WHERE "
            "codigo_parceiro. ⚠️ intercompany DOMINA rankings (grupos 111/119 — um único "
            "parceiro interno > 30× o maior devedor de mercado): SEMPRE exiba eh_intercompany "
            "e deixe o usuário decidir o recorte — flag, nunca filtro escondido."
        ),
        "fonte": "mart_financeiro.wide_posicao_clientes",
    },
    "cartao_repasse": {
        "titulo": "Quanto temos a receber de cartão / atraso da adquirente",
        "regra": (
            "A POSIÇÃO a receber de cartão (quanto a adquirente nos deve) sai SEMPRE do razão: "
            "SUM(debito−credito) de fato_lancamentos_contabeis nas contas 1.1.2.02.001 (débito) "
            "e 1.1.2.02.002 (crédito) — ordem de R$2,5M. ⚠️ NUNCA some os vouchers de cartão "
            "(stg_sap.voucher_cartao_ocrh) como carteira: o voucher nunca fecha no SAP da Fast, "
            "e a soma dá ~13× a posição real. Não há tabela com o detalhe voucher a voucher."
        ),
        "fonte": "mart_financeiro.fato_lancamentos_contabeis (contas 1.1.2.02%)",
    },
    "juros_multa": {
        "titulo": "Juros/multa recebidos e descontos concedidos (regra do razão)",
        "regra": (
            "As colunas juros/multa/desconto da fato_baixas_contas_a_receber estão MORTAS na "
            "origem desde 2024 (campos U_* da RCT2 que o SAP da Fast parou de preencher — 43 "
            "baixas com encargo na história toda). Somá-las e concluir 'não cobramos juros' é "
            "ERRADO: os encargos reais vivem no RAZÃO, nas contas de receita financeira "
            "(juros/multa recebidos) e de desconto concedido — responda por "
            "fato_lancamentos_contabeis filtrando essas contas no plano de contas."
        ),
        "fonte": "mart_financeiro.fato_lancamentos_contabeis (contas de receita financeira)",
    },
    "ponte_variacao_receber": {
        "titulo": "Por que a carteira variou de ontem para hoje? (ponte pelo razão)",
        "regra": (
            "A variação diária da carteira fecha AO CENTAVO pelo razão (partida dobrada — a "
            "mesma régua do teste-âncora T1): variação = Σ(debito−credito) de "
            "fato_lancamentos_contabeis nas contas de carteira (1.1.2.01.001/002/003) no dia, "
            "decomposta por origem (13=faturado +, 24=recebido −, 14=devolvido −, 30=ajuste ±) "
            "e por parceiro. A fato_contas_a_receber explica os COMPONENTES (novas NFs por "
            "data_emissao, baixas por data_fechamento/motivo), mas a ponte oficial é o razão. "
            "⚠️ Frescor: razão constrói 1x/dia (06:00, D-1); a fato é horária — não compare "
            "posições de frescores diferentes ao centavo."
        ),
        "fonte": "mart_financeiro.fato_lancamentos_contabeis; mart_financeiro.fato_contas_a_receber",
    },
    "margem": {
        "titulo": "Margem de contribuição (venda: custo do dia; orçamento: custo atual da lista 178)",
        "regra": (
            "fato_vendas e fato_orcamentos têm margem_contribuicao_valor (R$, somável), "
            "margem_linha_pct (%; renomeada de margem_linha_varejo em jul/2026 — vale p/ todo canal) "
            "e margem_contribuicao_pct (participação da linha no documento — não some entre "
            "documentos). A BASE DIFERE entre as duas: na fato_vendas (NF) a margem usa o custo da "
            "lista 178 DO DIA DA VENDA, que o SAP congela na nota (INV1.U_MARGEM = preço ÷ custo; "
            "custo = preço ÷ U_MARGEM) — reajuste posterior da lista não muda venda passada; linha "
            "sem essa margem (raro) vem com custo e margem NULL (linha grátis: margem 0) e o motivo "
            "em situacao_margem ('preenchida' = calculada). Na fato_orcamentos a margem usa o custo ATUAL da lista 178, "
            "com custo ausente/zero como PLACEHOLDER 1 (nunca NULL, mas inflada ~100%). Comparar "
            "margem cotada com realizada mistura as duas bases. SÓ NF DE VENDA E ORÇAMENTO TÊM "
            "MARGEM: na fato_vendas a DEVOLUÇÃO vem com margem e custo NULL (devolução não é venda) — "
            "considere isso ao agregar. Custo placeholder 1,00 na lista também infla a margem (~100%). "
            "Como não capta bonificação de fornecedor, a margem pode vir NEGATIVA em vendas abaixo do "
            "custo de lista — não é bug. A margem comercial usa margem_contribuicao_valor. "
            "Margem agregada "
            "(média/período/por dimensão) = SUM(margem_contribuicao_valor) / SUM(total_linha) "
            "(a tool 'margem', onde estiver disponível, entrega a soma, o total e o %)."
        ),
        "fonte": "mart_vendas.fato_vendas; mart_vendas.fato_orcamentos; tool margem",
    },
    "kit_carga": {
        "titulo": "kit_carga = recorte varejo/atacado",
        "regra": (
            "fato_vendas.kit_carga vale 'varejo', 'atacado' ou 'não classificado'. É a fonte do "
            "recorte varejo/atacado das análises. 'não classificado' = U_KITCARGA do SAP veio 'P' "
            "(pendente, vendedor não preencheu): fica fora dos KPIs de varejo/atacado mas continua "
            "somando no total. Na DRE (fato_dre_lojas) o recorte é outro: a compra ordem e o "
            "centro de custo de cada linha — o kit atacado vai para CO_ATA/CC_ATA, menos nas "
            "lojas de franquias (07/45), obras (37/38/41; 49 até out/2026) e Paraguai (50), e a "
            "nota sem kit fica fora da DRE — ver dre_loja. A DRE se recorta por CO e CC, nunca "
            "por kit_carga."
        ),
        "fonte": "mart_vendas.fato_vendas.kit_carga",
    },
    "metas": {
        "titulo": "Metas de vendedor (realizado × meta)",
        "regra": (
            "mart_vendas.fato_metas tem grão de meta DIÁRIA por vendedor/canal/loja (canal = "
            "'atacado'/'varejo'; meta_diaria em R$; codigo_loja_meta é a loja da meta). Atingimento = "
            "realizado (SUM(total_linha) de fato_vendas) ÷ meta (SUM(meta_diaria) de fato_metas), no "
            "MESMO período/recorte. ⚠️ meta_diaria=0 em ~18% das linhas (férias/afastamento) — meta 0 "
            "≠ sem meta (a linha existe de propósito): use NULLIF(meta,0) para não dividir por zero. "
            "Junte realizado×meta por codigo_funcionario (e por canal, se comparar canal certo com "
            "canal certo — kit_carga da venda × canal da meta)."
        ),
        "fonte": "mart_vendas.fato_metas; mart_vendas.fato_vendas",
    },
    "fiscal_saida": {
        "titulo": "Apuração fiscal de NF de saída (mart_fiscal.fato_nf_saida)",
        "regra": (
            "fato_nf_saida é a apuração de TRIBUTO por linha de NF de saída — NÃO confundir com "
            "fato_vendas (receita líquida comercial). Diferenças que importam:\n"
            "  • Escopo: o fato fiscal NÃO aplica a whitelist comercial do BI — inclui TODAS as NF "
            "de saída (transferências, complementos, intercompany, parceiros ocultos). Por isso tem "
            "mais linhas que fato_vendas. Para faturamento comercial use fato_vendas/tool faturamento.\n"
            "  • Impostos: ICMS/PIS/COFINS/FCP têm base/alíquota/valor por linha (de INV4). "
            "total_impostos = soma de todos os tributos da linha.\n"
            "  • NCM: codigo_ncm/descricao_ncm vêm do CADASTRO do item (OITM→ONCM) = NCM atual; o "
            "campo de NCM da linha no SAP está vazio. CFOP/CST vêm da linha (INV1).\n"
            "  • Sinal: valores informados como na NF (cancelado é flag, SEM sinal aplicado).\n"
            "  • Data: data = data_emissao (DocDate, mês fiscal). A coluna data do fato_vendas é a "
            "data do documento (TaxDate): numa mesma nota as duas podem cair em meses diferentes.\n"
            "  • Cruzar com: dim_item (família/NCM), dim_parceiro (cliente + UF → ICMS interestadual), "
            "dim_filial, dim_data. Use a tool fiscal_saida para agregados prontos."
        ),
        "fonte": "mart_fiscal.fato_nf_saida (tool fiscal_saida)",
    },
    "vagas_rh": {
        "titulo": "Controle de vagas de recrutamento (mart_rh.wide_vagas / tool vagas)",
        "regra": (
            "wide_vagas tem 1 linha por vaga (id_vaga), vinda de planilha SharePoint mantida pelo RH "
            "(atualização horária). É o domínio do agente Lia (dedicado ao RH). Pontos canônicos:\n"
            "  • Sem filtro de negócio: traz status_vaga 'Aberta', 'Fechada' E 'Cancelada' — o RH "
            "acompanha cancelamentos. Status só vira 'Fechada' COM contratação.\n"
            "  • SLA do RH = 10 dias. data_fechamento NÃO encerra a vaga (segue com gestor/documentos), "
            "mas é o marco em que a vaga SAI DA MÃO DO RH — é o que o SLA mede. DOIS tempos distintos "
            "(não confundir): dias_no_rh = abertura→saída da mão do RH (base do SLA/farol); dias_em_aberto "
            "= abertura→CONTRATAÇÃO (data_admissao), ou até hoje/cancelamento = tempo total que a vaga ficou "
            "aberta. farol_sla (sobre dias_no_rh): verde <=7, amarelo 8-9, vermelho >=10. dias_restantes_sla "
            "e cumpriu_sla ('sim'/'nao', só p/ vagas que saíram do RH) também são sobre dias_no_rh.\n"
            "  • historico_processo é um log textual datado do andamento da vaga — leia-o antes de "
            "concluir algo sobre um caso específico.\n"
            "  • chamado_sults (em sla e detalhe) = nº do chamado do SULTS que originou a vaga. "
            "Identificador EXTERNO: não é chave nem tem unicidade garantida; NULL é o normal (nem "
            "toda vaga nasce de chamado) — vazio não é defeito e não mede cobertura. A tool não "
            "filtra por chamado nem por id_vaga: use detalhe com top alto e localize na lista.\n"
            "  • Salários (salario_experiencia etc.) são parse de texto livre — vêm ESPARSOS (campo "
            "majoritariamente texto tipo 'Não se aplica'); não conclua faixa salarial sem checar a "
            "cobertura. confidencial é flag 'sim'/'nao'.\n"
            "  • PII: candidato_aprovado é nome de pessoa (exposição liberada para o grupo de RH).\n"
            "  • Sem joins dimensionais ainda (fase 2): agregue pelas próprias colunas da fato. A tool "
            "vagas tem 4 relatórios: resumo, sla (farol), recrutadores (produtividade) e detalhe.\n"
            "  • A aba Mapeamento_Candidatos (funil de candidatos) ainda NÃO está no DW (fase 2)."
        ),
        "fonte": "mart_rh.wide_vagas (tool vagas)",
    },
    "grao": {
        "titulo": "Grão e chave dos fatos (DocEntry não é único global)",
        "regra": (
            "O DocEntry do SAP NÃO é único globalmente, só dentro de cada tipo_documento. A chave "
            "funcional dos fatos transacionais é (tipo_documento, doc_entry[, numero_linha]); a "
            "surrogate id_documento = '<tipo>-<doc_entry>' (ex.: 'nf-368971'). Grãos não-transacionais: "
            "financeiro = (id_transacao, numero_linha); estoque snapshot = (codigo_item, codigo_deposito)."
        ),
        "fonte": "models/_overview.md (convenções); schema.yml dos fatos",
    },
}
