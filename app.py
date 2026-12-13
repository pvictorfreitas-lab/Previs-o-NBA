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


@st.cache_data(ttl=300, show_spinner=False)
def placar(dia):
    r = requests.get(BASE, params={"dates": dia.strftime("%Y%m%d")}, timeout=20)
    r.raise_for_status()
    return r.json().get("events", [])


def jogos_finalizados(antes_de, dias=30):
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


def projecao_para(historico, casa, fora):
    m_casa = media_time(historico, casa)
    m_fora = media_time(historico, fora)
    if m_casa is None or m_fora is None:
        return None
    return m_casa + m_fora


def carregar_registro():
    if os.path.exists(REG):
        return pd.read_csv(REG, dtype=str, keep_default_na=False)
    return pd.DataFrame(columns=COLS)


def gravar_registro(df):
    df.to_csv(REG, index=False)


def jogos_do_dia(d, registro):
    historico = jogos_finalizados(d)
    linhas = []
    mudou = False
    for ev in placar(d):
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

        item = {
            "Jogo": f"{fora} @ {casa}",
            "Horário": hora,
            "Status": ev["status"]["type"]["shortDetail"],
        }

        if estado == "pre":
            ja = registro[registro["game_id"] == game_id]
            if ja.empty:
                proj = projecao_para(historico, casa, fora)
                if proj is not None:
                    nova = pd.DataFrame([{
                        "game_id": game_id,
                        "data_jogo": d.isoformat(),
                        "jogo": f"{fora} @ {casa}",
                        "projecao": f"{proj:.1f}",
                        "linha": "" if linha is None else str(linha),
                        "registrado_em": dt.datetime.now(FUSO_BR).strftime("%d/%m/%Y %H:%M"),
                    }])
                    registro = pd.concat([registro, nova], ignore_index=True)
                    mudou = True
                    item["Projeção total"] = f"{proj:.1f}"
                else:
                    item["Projeção total"] = "-"
            else:
                item["Projeção total"] = ja.iloc[0]["projecao"]
            item["Linha"] = linha if linha else "-"
        else:
            item["Placar"] = f'{lado["away"]["score"]} x {lado["home"]["score"]}'
            item["Projeção"] = "Oculta após o início (veja em Conferir)"

        linhas.append(item)

    if mudou:
        gravar_registro(registro)
    return linhas, registro


def conferir(dia, registro):
    historico = jogos_finalizados(dia)
    linhas = []
    for ev in placar(dia):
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

        lado_proj = lado_real = acertou = None
        if linha not in (None, ""):
            linha = float(linha)
            if proj != linha and real != linha:
                lado_proj = "Acima" if proj > linha else "Abaixo"
                lado_real = "Acima" if real > linha else "Abaixo"
                acertou = lado_proj == lado_real

        linhas.append({
            "Jogo": f"{fora} @ {casa}",
            "Origem": origem,
            "Projeção": round(proj, 1),
            "Real": real,
            "Erro": round(proj - real, 1),
            "Linha": linha if linha not in (None, "") else "-",
            "Projeção disse": lado_proj or "-",
            "Resultado": lado_real or "-",
            "Acertou": "Sim" if acertou else ("Não" if acertou is False else "-"),
        })
    return linhas


st.title("Previsões NBA")
aba1, aba2 = st.tabs(["Hoje e próximos", "Conferir passados"])

with aba1:
    st.caption(
        "Horários em Brasília. A projeção é gravada antes do início do jogo "
        "e some da tela depois que a bola sobe. Estimativa, não garantia."
    )
    registro = carregar_registro()
    hoje = dt.date.today()
    for d in [hoje, hoje + dt.timedelta(days=1)]:
        st.subheader(d.strftime("%d/%m/%Y"))
        lista, registro = jogos_do_dia(d, registro)
        if not lista:
            st.write("Sem jogos.")
        else:
            st.dataframe(pd.DataFrame(lista), hide_index=True, use_container_width=True)

with aba2:
    st.caption(
        "Usa a projeção gravada antes do início. Quando não houver registro, "
        "a projeção é reconstruída com os jogos anteriores, e aparece como tal."
    )
    dia = st.date_input("Dia dos jogos", dt.date.today() - dt.timedelta(days=1))
    if st.button("Conferir"):
        with st.spinner("Calculando..."):
            linhas = conferir(dia, carregar_registro())
        if not linhas:
            st.info("Nenhum jogo finalizado nesse dia.")
        else:
            df = pd.DataFrame(linhas)
            st.dataframe(df, hide_index=True, use_container_width=True)
            st.metric("Erro médio absoluto", f"{df['Erro'].abs().mean():.1f} pts")
            com_linha = df[df["Acertou"] != "-"]
            if len(com_linha):
                acertos = (com_linha["Acertou"] == "Sim").sum()
                st.metric("Acertou o lado da linha", f"{acertos} de {len(com_linha)}")
