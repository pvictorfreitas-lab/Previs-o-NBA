import datetime as dt

import numpy as np
import pandas as pd
import requests
import streamlit as st

BASE = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard"

st.set_page_config(page_title="Conferir previsões", layout="centered")


@st.cache_data(ttl=3600, show_spinner=False)
def placar(dia):
    r = requests.get(BASE, params={"dates": dia.strftime("%Y%m%d")}, timeout=20)
    r.raise_for_status()
    return r.json().get("events", [])


def jogos_finalizados(antes_de, dias=30):
    # jogos já terminados nos dias anteriores, do mais antigo para o mais recente
    jogos = []
    for i in range(dias, 0, -1):
        d = antes_de - dt.timedelta(days=i)
        for ev in placar(d):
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


def conferir(dia):
    historico = jogos_finalizados(dia)
    linhas = []
    for ev in placar(dia):
        comp = ev["competitions"][0]
        if not comp["status"]["type"]["completed"]:
            continue
        lado = {c["homeAway"]: c for c in comp["competitors"]}
        casa = lado["home"]["team"]["abbreviation"]
        fora = lado["away"]["team"]["abbreviation"]
        real = float(lado["home"]["score"]) + float(lado["away"]["score"])

        m_casa = media_time(historico, casa)
        m_fora = media_time(historico, fora)
        if m_casa is None or m_fora is None:
            continue
        proj = m_casa + m_fora

        odds = comp.get("odds") or [{}]
        linha = odds[0].get("overUnder")

        lado_proj = lado_real = acertou = None
        if linha is not None:
            linha = float(linha)
            if proj != linha and real != linha:
                lado_proj = "Acima" if proj > linha else "Abaixo"
                lado_real = "Acima" if real > linha else "Abaixo"
                acertou = lado_proj == lado_real

        linhas.append({
            "Jogo": f"{fora} @ {casa}",
            "Projeção": round(proj, 1),
            "Real": real,
            "Erro": round(proj - real, 1),
            "Linha": linha if linha is not None else "-",
            "Projeção disse": lado_proj or "-",
            "Resultado": lado_real or "-",
            "Acertou": "Sim" if acertou else ("Não" if acertou is False else "-"),
        })
    return linhas


st.title("Conferir previsões passadas")
st.caption(
    "Cada projeção usa só jogos anteriores ao dia analisado. "
    "Estimativa estatística, não garantia de resultado."
)

dia = st.date_input("Dia dos jogos", dt.date.today() - dt.timedelta(days=1))

if st.button("Conferir"):
    with st.spinner("Calculando (a primeira vez demora mais)..."):
        linhas = conferir(dia)
    if not linhas:
        st.info("Nenhum jogo finalizado com histórico suficiente nesse dia.")
    else:
        df = pd.DataFrame(linhas)
        st.dataframe(df, hide_index=True, use_container_width=True)
        st.metric("Erro médio absoluto", f"{df['Erro'].abs().mean():.1f} pts")
        com_linha = df[df["Acertou"] != "-"]
        if len(com_linha):
            acertos = (com_linha["Acertou"] == "Sim").sum()
            st.metric(
                "Acertou o lado da linha",
                f"{acertos} de {len(com_linha)}",
            )
