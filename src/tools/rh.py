#!/usr/bin/env python3
"""Tool de RH — controle de vagas sobre mart_rh.wide_vagas.

Recrutamento & Seleção (R&S): a wide_vagas tem 1 linha por vaga, com ciclo de vida
(abertura → saída da mão do RH / admissão / cancelamento), recrutador, unidade de
negócios, cargo, SLA, tempo de preenchimento e o nº do chamado do SULTS que originou a
vaga (`chamado_sults`; NULL na maioria — nem toda vaga nasce de chamado). Fonte: planilha
SharePoint mantida pela área de RH (full_reload horário). Traz TODOS os status
(Aberta/Fechada/Cancelada) — sem filtro de negócio. É a única ferramenta liberada para o
agente Lia (dedicado ao RH).

Relatórios (`relatorio`):
- 'resumo'       agrega por dimensão (total, por status, tempo médio, salário médio).
- 'sla'          "quantas vagas em aberto": total + as que ainda estão na mão do RH
                 (farol de risco) + as já entregues ao gestor. Tem resposta pronta.
- 'recrutadores' produtividade por recrutador (volume, % no SLA, variedade).
- 'detalhe'      vagas individuais, com histórico do processo (texto) e PII.

⚠️ PII: o modo 'detalhe' retorna `candidato_aprovado` (nome de pessoa) — exposição
liberada para uso interno do grupo de RH no Teams.
"""
from typing import List, Dict, Any

from app import mcp
from core.db import execute_query


# Dimensões de agrupamento do modo 'resumo' (colunas da própria fato — sem joins,
# a wide_vagas é desnormalizada). null = rótulo para valor ausente.
_DIMENSOES_VAGAS = {
    "recrutador":      {"col": "fv.recrutador_responsavel", "null": "(sem recrutador)"},
    "unidade_negocio": {"col": "fv.unidade_negocio",        "null": "(sem unidade)"},
    "status":          {"col": "fv.status_vaga",            "null": "(sem status)"},
    "rotulo_vaga":     {"col": "fv.rotulo_vaga",            "null": "(sem rótulo)"},
    "tipo_contrato":   {"col": "fv.tipo_contrato",          "null": "(sem tipo)"},
    "motivo_abertura": {"col": "fv.motivo_abertura",        "null": "(sem motivo)"},
    "mes":             {"col": "fv.mes",                    "null": "(sem mês)"},
}


@mcp.tool()
def vagas(
    relatorio: str = "resumo",
    agrupar_por: str = "status",
    status: str = "",
    recrutador: str = "",
    unidade_negocio: str = "",
    data_inicio: str = "",
    data_fim: str = "",
    top: int = 50,
) -> Dict[str, Any]:
    """Análise de vagas de recrutamento (R&S) a partir de mart_rh.wide_vagas.

    Consome a fato canônica de RH (1 linha por vaga, todos os status). O período
    filtra sempre por `data_abertura`.

    SLA do RH (regra de negócio): `data_fechamento` é quando a vaga SAI DA MÃO DO RH
    (o processo segue com gestor/documentos, mas é o marco do RH). O SLA é de 10 dias;
    `farol_sla` = verde (<=7) / amarelo (8-9) / vermelho (>=10). Status só vira 'Fechada'
    com contratação.

    `chamado_sults` (em 'sla' e 'detalhe') é o nº do chamado do SULTS que originou a vaga.
    Identificador EXTERNO: não é chave, não tem unicidade garantida e NULL é o normal (nem
    toda vaga nasce de chamado) — vazio não é defeito nem entra em `qualidade_obs`. A tool
    não filtra por chamado, id_vaga ou cargo de propósito (o recorte fino é do agente): para
    achar uma vaga específica ou "todas as vagas de X", chame 'detalhe' sem `status`, com
    `top` alto (máx 1000), e localize na lista.

    Relatórios (`relatorio`):
    - 'resumo' (padrão): agrega por `agrupar_por` — total de vagas, contagem por status,
        tempo médio no processo e salário médio na experiência.
    - 'sla': use SEMPRE para "quantas vagas em aberto". Responde com as DUAS óticas —
        total em aberto, quantas ainda **na mão do RH** (sem data de fechamento, com
        farol de risco) e quantas **já entregues ao gestor** (com data de fechamento). O
        farol de risco vale só para as que estão na mão do RH. Devolve `resposta_sugerida`
        (frase pronta) e `observacoes` (inferências factuais). `dados` = as vagas na mão do RH.
    - 'recrutadores': produtividade por recrutador — volume, contratadas, % dentro do
        SLA, tempo médio de fechamento e variedade de cargos/unidades.
    - 'detalhe': vagas individuais (id_vaga, chamado_sults, cargo, status, datas, SLA...)
        com o histórico do processo (texto) e o nome do candidato aprovado (PII),
        ordenadas por data de abertura desc.

    Args:
        relatorio: 'resumo' | 'sla' | 'recrutadores' | 'detalhe'
        agrupar_por: só 'resumo' — 'status' (padrão), 'recrutador', 'unidade_negocio',
            'rotulo_vaga', 'tipo_contrato', 'motivo_abertura' ou 'mes'
        status: filtra por status — 'Aberta', 'Fechada' ou 'Cancelada' ('' = todos;
            em 'sla' o padrão é só Abertas, a menos que você informe um status)
        recrutador: filtra por recrutador (LIKE; '' = todos)
        unidade_negocio: filtra por unidade de negócios (ex.: 'DCS', 'CSC'; '' = todas)
        data_inicio: YYYY-MM-DD sobre data_abertura (opcional; '' = sem início)
        data_fim:    YYYY-MM-DD sobre data_abertura (opcional; '' = sem fim)
        top: máximo de linhas retornadas (padrão 50, máx 1000)
    """
    if relatorio not in ("resumo", "sla", "recrutadores", "detalhe"):
        raise ValueError("relatorio deve ser: 'resumo', 'sla', 'recrutadores' ou 'detalhe'")
    top_n = max(1, min(int(top), 1000))

    # Filtros comuns (valores via parâmetros — nunca interpolados).
    where: List[str] = []
    params: List[Any] = []
    if status:
        where.append("fv.status_vaga = ?")
        params.append(status)
    elif relatorio == "sla":
        # 'sla' foca nas vagas em andamento por padrão (o farol é sobre o que ainda
        # corre risco de estourar). Informe `status` para sobrepor.
        where.append("fv.status_vaga = ?")
        params.append("Aberta")
    if recrutador:
        where.append("fv.recrutador_responsavel LIKE ?")
        params.append(f"%{recrutador}%")
    if unidade_negocio:
        where.append("fv.unidade_negocio = ?")
        params.append(unidade_negocio)
    if data_inicio:
        where.append("fv.data_abertura >= ?")
        params.append(data_inicio)
    if data_fim:
        where.append("fv.data_abertura <= ?")
        params.append(data_fim)
    where_clause = " AND ".join(where) if where else "1=1"

    # ── Detalhe: vagas individuais (com histórico + PII candidato_aprovado) ──────
    if relatorio == "detalhe":
        query = f"""
        SELECT TOP {top_n}
            fv.id_vaga, fv.chamado_sults, fv.cargo, fv.status_vaga, fv.etapa_rs, fv.farol_sla,
            fv.recrutador_responsavel, fv.unidade_negocio, fv.rotulo_vaga,
            fv.nivel_atribuido, fv.tipo_contrato, fv.gestor_solicitante,
            fv.motivo_abertura, fv.candidato_aprovado,
            fv.data_abertura, fv.data_fechamento, fv.data_admissao,
            fv.dias_no_rh, fv.dias_em_aberto, fv.dias_restantes_sla, fv.cumpriu_sla,
            fv.salario_experiencia, fv.fonte,
            fv.vaga_consistente, fv.qualidade_obs,
            fv.historico_processo
        FROM mart_rh.wide_vagas fv
        WHERE {where_clause}
        ORDER BY fv.data_abertura DESC;
        """
        rows = execute_query(query, tuple(params))
        return {
            "dados": rows,
            "total_linhas": len(rows),
            "resumo": {
                "relatorio": relatorio,
                "status": status or "todos",
                "periodo": f"{data_inicio or 'início'} a {data_fim or 'hoje'}",
                "nota": "historico_processo traz o andamento datado da vaga — leia antes de concluir. "
                        "vaga_consistente='nao' indica preenchimento inconsistente (fonte manual): "
                        "trate os números dessa vaga com ressalva e cite o motivo de qualidade_obs. "
                        "chamado_sults vazio = vaga que não nasceu de chamado do SULTS — não é erro.",
            },
            "query_executada": query,
        }

    # ── SLA: "vagas em aberto" com as duas óticas + farol só de quem está no RH ──
    # "Em aberto" tem dois sentidos: (a) status Aberta (não contratada) e (b) ainda na
    # MÃO DO RH (sem data de fechamento). O farol de RISCO vale só para (b) — as Abertas
    # já COM data de fechamento saíram da mão do RH (parte dele concluída) e entram só
    # como histórico (cumpriu_sla), fora do farol. `dados` = as que ainda dependem do RH.
    if relatorio == "sla":
        query = f"""
        SELECT TOP {top_n}
            fv.id_vaga, fv.chamado_sults, fv.cargo, fv.recrutador_responsavel, fv.unidade_negocio,
            fv.status_vaga, fv.farol_sla, fv.data_abertura, fv.data_fechamento,
            fv.dias_no_rh, fv.dias_em_aberto, fv.dias_restantes_sla, fv.cumpriu_sla, fv.sla_rh_dias,
            fv.vaga_consistente, fv.qualidade_obs
        FROM mart_rh.wide_vagas fv
        WHERE {where_clause}
        ORDER BY fv.dias_no_rh DESC;
        """
        rows = execute_query(query, tuple(params))
        sla_dias = (rows[0].get("sla_rh_dias") if rows else None) or 10

        na_mao = [r for r in rows if r.get("data_fechamento") is None]
        entregue = [r for r in rows if r.get("data_fechamento") is not None]

        # farol de risco: SÓ as que ainda estão na mão do RH
        dist: Dict[str, int] = {"vermelho": 0, "amarelo": 0, "verde": 0}
        for r in na_mao:
            f = r.get("farol_sla")
            if f in dist:
                dist[f] += 1
        # histórico das já entregues (a parte do RH terminou)
        entregues_dentro = sum(1 for r in entregue if r.get("cumpriu_sla") == "sim")
        entregues_fora = sum(1 for r in entregue if r.get("cumpriu_sla") == "nao")
        # qualidade do preenchimento (fonte manual): vagas com data inconsistente
        inconsistentes = sum(1 for r in rows if r.get("vaga_consistente") == "nao")

        # frase pronta — evita o agente responder só o número
        resposta = (
            f"Temos {len(rows)} vaga(s) em aberto (status Aberta). Dessas, "
            f"{len(na_mao)} ainda estão na mão do RH (SLA de {sla_dias} dias correndo) e "
            f"{len(entregue)} já foram entregues ao gestor (parte do RH concluída, "
            f"aguardando entrevista/documentos/admissão)."
        )
        if na_mao:
            resposta += (
                f" Entre as {len(na_mao)} na mão do RH — farol: "
                f"{dist['vermelho']} vermelho (SLA estourado), "
                f"{dist['amarelo']} amarelo, {dist['verde']} verde."
            )

        # inteligência sobre os dados: inferências FACTUAIS (contadas dos próprios
        # números; sem atribuir causa nem extrapolar).
        obs: List[str] = []
        if not na_mao:
            obs.append("Nenhuma vaga em aberto está na mão do RH agora — todas já foram entregues ao gestor.")
        else:
            if dist["vermelho"]:
                obs.append(
                    f"{dist['vermelho']} de {len(na_mao)} vaga(s) na mão do RH já passaram do SLA de {sla_dias} dias."
                )
            mais = na_mao[0]  # rows vem por dias_no_rh desc (tempo do RH)
            d = mais.get("dias_no_rh") or 0
            extra = d - sla_dias
            if extra > 0:
                obs.append(
                    f"Mais crítica: vaga {mais.get('id_vaga')} ({mais.get('cargo')}, {mais.get('unidade_negocio')}), "
                    f"{d} dias em aberto ({extra} além do SLA), com {mais.get('recrutador_responsavel')}."
                )
            else:
                obs.append(
                    f"A mais antiga na mão do RH é a vaga {mais.get('id_vaga')} ({mais.get('cargo')}), "
                    f"{d} dias — ainda dentro do SLA."
                )
        if entregue:
            obs.append(
                f"Das {len(entregue)} já entregues ao gestor, {entregues_dentro} cumpriram o SLA de "
                f"{sla_dias} dias e {entregues_fora} estouraram (histórico — a parte do RH já terminou)."
            )
        if inconsistentes:
            obs.append(
                f"{inconsistentes} vaga(s) em aberto têm datas inconsistentes (preenchimento manual) — "
                f"os tempos/farol dessas podem enganar; veja qualidade_obs e trate com ressalva."
            )

        return {
            "dados": na_mao,                 # lista acionável: só as que ainda dependem do RH
            "total_linhas": len(na_mao),
            "resumo": {
                "relatorio": relatorio,
                "status": status or "Aberta (padrão)",
                "periodo": f"{data_inicio or 'início'} a {data_fim or 'hoje'}",
                "sla_dias": sla_dias,
                "vagas_em_aberto": len(rows),          # status Aberta (definição de vaga)
                "na_mao_do_rh": len(na_mao),           # SLA ainda correndo (sem fechamento)
                "entregue_ao_gestor": len(entregue),   # já saiu da mão do RH (com fechamento)
                "entregues_dentro_sla": entregues_dentro,
                "entregues_fora_sla": entregues_fora,
                "por_farol": dist,                     # SÓ as na mão do RH
                "inconsistentes": inconsistentes,      # datas inconsistentes (qualidade)
            },
            "resposta_sugerida": resposta,
            "observacoes": obs,
            "query_executada": query,
        }

    # ── Recrutadores: produtividade por pessoa do RH ────────────────────────────
    if relatorio == "recrutadores":
        query = f"""
        SELECT TOP {top_n}
            ISNULL(fv.recrutador_responsavel, '(sem recrutador)') AS recrutador,
            COUNT(*) AS total_vagas,
            SUM(CASE WHEN fv.status_vaga = 'Fechada'   THEN 1 ELSE 0 END) AS contratadas,
            SUM(CASE WHEN fv.status_vaga = 'Aberta'    THEN 1 ELSE 0 END) AS em_andamento,
            SUM(CASE WHEN fv.status_vaga = 'Cancelada' THEN 1 ELSE 0 END) AS canceladas,
            AVG(CASE WHEN fv.data_fechamento IS NOT NULL
                     THEN CAST(fv.dias_no_rh AS decimal(10, 1)) END) AS media_dias_fechamento,
            SUM(CASE WHEN fv.cumpriu_sla = 'sim' THEN 1 ELSE 0 END) AS dentro_do_sla,
            SUM(CASE WHEN fv.cumpriu_sla = 'nao' THEN 1 ELSE 0 END) AS fora_do_sla,
            COUNT(DISTINCT fv.cargo)           AS variedade_cargos,
            COUNT(DISTINCT fv.unidade_negocio) AS variedade_unidades
        FROM mart_rh.wide_vagas fv
        WHERE {where_clause}
        GROUP BY ISNULL(fv.recrutador_responsavel, '(sem recrutador)')
        ORDER BY COUNT(*) DESC;
        """
        rows = execute_query(query, tuple(params))
        return {
            "dados": rows,
            "total_linhas": len(rows),
            "resumo": {
                "relatorio": relatorio,
                "periodo": f"{data_inicio or 'início'} a {data_fim or 'hoje'}",
                "sla_dias": 10,
                "nota": "% no SLA = dentro_do_sla / (dentro_do_sla + fora_do_sla); só conta vagas que saíram da mão do RH.",
            },
            "query_executada": query,
        }

    # ── Resumo: agregação por dimensão ───────────────────────────────────────────
    if agrupar_por not in _DIMENSOES_VAGAS:
        raise ValueError(
            f"agrupar_por deve ser um de: {list(_DIMENSOES_VAGAS.keys())}"
        )
    cfg = _DIMENSOES_VAGAS[agrupar_por]
    dim_expr = f"ISNULL({cfg['col']}, '{cfg['null']}')"
    query = f"""
    SELECT TOP {top_n}
        {dim_expr} AS {agrupar_por},
        COUNT(*) AS total_vagas,
        SUM(CASE WHEN fv.status_vaga = 'Aberta'    THEN 1 ELSE 0 END) AS abertas,
        SUM(CASE WHEN fv.status_vaga = 'Fechada'   THEN 1 ELSE 0 END) AS fechadas,
        SUM(CASE WHEN fv.status_vaga = 'Cancelada' THEN 1 ELSE 0 END) AS canceladas,
        SUM(CASE WHEN fv.vaga_consistente = 'nao'  THEN 1 ELSE 0 END) AS inconsistentes,
        AVG(CAST(fv.dias_no_rh AS decimal(10, 1)))       AS media_dias_no_rh,
        AVG(CAST(fv.dias_em_aberto AS decimal(10, 1)))   AS media_dias_em_aberto,
        AVG(CAST(fv.salario_experiencia AS decimal(12, 2))) AS media_salario_experiencia
    FROM mart_rh.wide_vagas fv
    WHERE {where_clause}
    GROUP BY {dim_expr}
    ORDER BY COUNT(*) DESC;
    """
    rows = execute_query(query, tuple(params))

    total_vagas = sum(int(r.get("total_vagas") or 0) for r in rows)
    return {
        "dados": rows,
        "total_linhas": len(rows),
        "resumo": {
            "relatorio": relatorio,
            "agrupar_por": agrupar_por,
            "status": status or "todos",
            "periodo": f"{data_inicio or 'início'} a {data_fim or 'hoje'}",
            "total_vagas": total_vagas,
        },
        "query_executada": query,
    }
