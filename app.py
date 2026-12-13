import datetime as dt
import os

import numpy as np
import pandas as pd
import requests
import streamlit as st

BASE = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard"
FUSO_BR = dt.timezone(dt.timedelta(hours=-3))
REG = "previsoes.csv"
COLS = ["game_id", "data_jogo", "jogo", "projecao", "linha", "registrado_em"]

st.set_page_config(page_title="Previsões NBA", layout="centered")


@st.cache_data(ttl=60, show_spinner=False)
def placar_recente(dia):
    r = requests.get(BASE, params={"dates": dia.strftime("%Y%m%d")}, timeout=20)
    r.raise_for_status()
    return r.json().get("events", [])


@st.cache_data(ttl=86400, show_spinner=False)
def placar_passado(dia):
    r = requests.get(BASE, params={"dates": dia.strftime("%Y%m%d")}, timeout=20)
    r.raise_for_status()
    return r.json().get("events", [])


def obter_placar(dia):
    hoje_br = dt.datetime.now(FUSO_BR).date()
    if dia >= hoje_br - dt.timedelta(days=1):
        return placar_recente(dia)
    return placar_passado(dia)


def jogos_finalizados(antes_de, dias=30):
    jogos = []
    for i in range(dias, 0, -1):
        d = antes_de - dt.timedelta(days=i)
        for ev in obter_placar(d):
            comp = ev["competitions"][0]
            if not comp["status"]["type"]["completed"]:
                continue
            lado = {c["homeAway"]: c for c in comp["competitors"]}
            jogos.append({
                "casa": lado["home"]["team"]["abbreviation"],
                "fora": lado["away"]["team"]["abbreviation"],
                "pts_casa": float(lado["home"]["score"]),
                "pts_fora": float(lado["away"]["score"]),
            })
    return jogos


def media_time(historico, sigla, n=10):
    pts = []
    for j in historico:
        if j["casa"] == sigla:
            pts.append(j["pts_casa"])
        elif j["fora"] == sigla:
            pts.append(j["pts_fora"])
    pts = pts[-n:]
    return float(np.mean(pts)) if len(pts) >= 5 else None


def projecao_para(historico, casa, fora):
    m_casa = media_time(historico, casa)
    m_fora = media_time(historico, fora)
    if m_casa is None or m_fora is None:
        return None
    return m_casa + m_fora


def projecao_ao_vivo(pts_atual, proj_pre, status_obj):
    if proj_pre is None:
        return None

    periodo = int(status_obj.get("period", 1))
    relogio = float(status_obj.get("clock", 0.0))

    if periodo <= 4:
        segundos_restantes = (4 - periodo) * 720.0 + relogio
        fracao_restante = max(0.0, min(1.0, segundos_restantes / 2880.0))
        return pts_atual + (proj_pre * fracao_restante)
    else:
        ritmo_por_seg = proj_pre / 2880.0
        return pts_atual + (ritmo_por_seg * relogio)


def sugerir_lado(proj, linha, margem_minima=0.0):
    if proj is None or linha in (None, "", "-"):
        return "-", "-"
    try:
        linha_val = float(linha)
    except (ValueError, TypeError):
        return "-", "-"

    diff = proj - linha_val
    diff_fmt = f"{diff:+.1f}"

    if abs(diff) < margem_minima or diff == 0:
        return "Neutro", diff_fmt
    if diff > 0:
        return "OVER", diff_fmt
    return "UNDER", diff_fmt


def carregar_registro():
    if os.path.exists(REG):
        return pd.read_csv(REG, dtype=str, keep_default_na=False)
    return pd.DataFrame(columns=COLS)


def gravar_registro(df):
    df.to_csv(REG, index=False)


def jogos_do_dia(d, registro, margem_minima=0.0):
    historico = jogos_finalizados(d)
    linhas = []
    mudou = False
    for ev in obter_placar(d):
        comp = ev["competitions"][0]
        lado = {c["homeAway"]: c for c in comp["competitors"]}
        casa = lado["home"]["team"]["abbreviation"]
        fora = lado["away"]["team"]["abbreviation"]
        game_id = str(ev["id"])
        estado = comp["status"]["type"]["state"]
        hora = dt.datetime.fromisoformat(
            ev["date"].replace("Z", "+00:00")
        ).astimezone(FUSO_BR).strftime("%H:%M")
        odds = comp.get("odds") or [{}]
        linha = odds[0].get("overUnder")

        ja = registro[registro["game_id"] == game_id]
        proj_pre = float(ja.iloc[0]["projecao"]) if not ja.empty else projecao_para(historico, casa, fora)

        item = {
            "Jogo": f"{fora} @ {casa}",
            "Horário": hora,
            "Status": ev["status"]["type"]["shortDetail"],
            "Placar": "-",
            "Projeção Pré": f"{proj_pre:.1f}" if proj_pre is not None else "-",
            "Projeção Ao Vivo": "-",
            "Linha": str(linha) if linha else "-",
            "Diff": "-",
            "Sugestão": "-",
        }

        if estado == "pre":
            if ja.empty and proj_pre is not None:
                nova = pd.DataFrame([{
                    "game_id": game_id,
                    "data_jogo": d.isoformat(),
                    "jogo": f"{fora} @ {casa}",
                    "projecao": f"{proj_pre:.1f}",
                    "linha": "" if linha is None else str(linha),
                    "registrado_em": dt.datetime.now(FUSO_BR).strftime("%d/%m/%Y %H:%M"),
                }])
                registro = pd.concat([registro, nova], ignore_index=True)
                mudou = True

            sug, diff_fmt = sugerir_lado(proj_pre, linha, margem_minima)
            item["Sugestão"] = sug
            item["Diff"] = diff_fmt

        elif estado == "in":
            pts_fora = float(lado["away"]["score"])
            pts_casa = float(lado["home"]["score"])
            pts_atual = pts_fora + pts_casa

            item["Placar"] = f"{int(pts_fora)} x {int(pts_casa)} ({int(pts_atual)})"
            proj_live = projecao_ao_vivo(pts_atual, proj_pre, ev["status"])
            if proj_live is not None:
                item["Projeção Ao Vivo"] = f"{proj_live:.1f}"
                sug, diff_fmt = sugerir_lado(proj_live, linha, margem_minima)
                item["Sugestão"] = sug
                item["Diff"] = diff_fmt

        else:
            pts_fora = int(float(lado["away"]["score"]))
            pts_casa = int(float(lado["home"]["score"]))
            item["Placar"] = f"{pts_fora} x {pts_casa} ({pts_fora + pts_casa})"

        linhas.append(item)

    if mudou:
        gravar_registro(registro)
    return linhas, registro


def conferir(dia, registro, margem_minima=0.0):
    historico = jogos_finalizados(dia)
    linhas = []
    for ev in obter_placar(dia):
        comp = ev["competitions"][0]
        if not comp["status"]["type"]["completed"]:
            continue
        lado = {c["homeAway"]: c for c in comp["competitors"]}
        casa = lado["home"]["team"]["abbreviation"]
        fora = lado["away"]["team"]["abbreviation"]
        game_id = str(ev["id"])
        real = float(lado["home"]["score"]) + float(lado["away"]["score"])

        reg = registro[registro["game_id"] == game_id]
        if not reg.empty:
            proj = float(reg.iloc[0]["projecao"])
            origem = "registrada antes"
            linha = reg.iloc[0]["linha"] or None
        else:
            proj = projecao_para(historico, casa, fora)
            origem = "reconstruída"
            odds = comp.get("odds") or [{}]
            linha = odds[0].get("overUnder")

        if proj is None:
            continue

        sugestao, diff_fmt = sugerir_lado(proj, linha, margem_minima)
        lado_real = "-"
        acertou = "-"

        if linha not in (None, ""):
            try:
                linha_val = float(linha)
                if real > linha_val:
                    lado_real = "OVER"
                elif real < linha_val:
                    lado_real = "UNDER"
                else:
                    lado_real = "Push"

                if sugestao in ("OVER", "UNDER") and lado_real in ("OVER", "UNDER"):
                    acertou = "Sim" if sugestao == lado_real else "Não"
            except (ValueError, TypeError):
                pass

        linhas.append({
            "Jogo": f"{fora} @ {casa}",
            "Origem": origem,
            "Projeção": round(proj, 1),
            "Real": real,
            "Erro": round(proj - real, 1),
            "Linha": linha if linha not in (None, "") else "-",
            "Diff": diff_fmt,
            "Sugestão": sugestao,
            "Resultado": lado_real,
            "Acertou": acertou,
        })
    return linhas


st.title("Previsões NBA")
aba1, aba2 = st.tabs(["Hoje e próximos", "Conferir passados"])

with aba1:
    col1, col2 = st.columns([3, 1])
    with col1:
        st.caption("Horários em Brasília. Sugestões baseadas na projeção vs. linha.")
    with col2:
        if st.button("Atualizar placar"):
            placar_recente.clear()
            st.rerun()

    margem_aba1 = st.slider(
        "Margem mínima de diferença para sugerir (pts)",
        min_value=0.0,
        max_value=15.0,
        value=2.0,
        step=0.5,
        key="margem_aba1",
    )

    registro = carregar_registro()
    hoje = dt.datetime.now(FUSO_BR).date()
    for d in [hoje, hoje + dt.timedelta(days=1)]:
        st.subheader(d.strftime("%d/%m/%Y"))
        lista, registro = jogos_do_dia(d, registro, margem_minima=margem_aba1)
        if not lista:
            st.write("Sem jogos.")
        else:
            st.dataframe(pd.DataFrame(lista), hide_index=True, use_container_width=True)

with aba2:
    st.caption(
        "Usa a projeção gravada antes do início. Quando não houver registro, "
        "a projeção é reconstruída com os jogos anteriores."
    )
    margem_aba2 = st.slider(
        "Margem mínima para avaliar sugestão (pts)",
        min_value=0.0,
        max_value=15.0,
        value=2.0,
        step=0.5,
        key="margem_aba2",
    )
    hoje = dt.datetime.now(FUSO_BR).date()
    dia = st.date_input("Dia dos jogos", hoje - dt.timedelta(days=1))
    if st.button("Conferir"):
        with st.spinner("Calculando..."):
            linhas = conferir(dia, carregar_registro(), margem_minima=margem_aba2)
        if not linhas:
            st.info("Nenhum jogo finalizado nesse dia.")
        else:
            df = pd.DataFrame(linhas)
            st.dataframe(df, hide_index=True, use_container_width=True)
            st.metric("Erro médio absoluto", f"{df['Erro'].abs().mean():.1f} pts")

            avaliados = df[df["Acertou"].isin(["Sim", "Não"])]
            if len(avaliados):
                acertos = (avaliados["Acertou"] == "Sim").sum()
                taxa = (acertos / len(avaliados)) * 100
                st.metric(
                    "Taxa de acerto (sugestões filtradas)",
                    f"{acertos} de {len(avaliados)} ({taxa:.1f}%)",
        )
