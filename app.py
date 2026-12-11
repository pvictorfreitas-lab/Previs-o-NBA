import time
import numpy as np
import pandas as pd
import streamlit as st
from nba_api.stats.static import players, teams
from nba_api.stats.endpoints import playergamelog, teamgamelog

TEMPORADA = "2026-27"
N_JOGOS = 10
DECAY = 0.9

st.set_page_config(page_title="Análise NBA", layout="centered")


@st.cache_data(ttl=60 * 60 * 6, show_spinner="Buscando jogos do jogador...")
def jogos_jogador(nome):
    achados = players.find_players_by_full_name(nome)
    if not achados:
        return None
    time.sleep(0.6)
    log = playergamelog.PlayerGameLog(
        player_id=achados[0]["id"], season=TEMPORADA, timeout=30
    ).get_data_frames()[0]
    return log.head(N_JOGOS)


@st.cache_data(ttl=60 * 60 * 6, show_spinner="Buscando jogos do time...")
def jogos_time(sigla):
    achados = teams.find_team_by_abbreviation(sigla.upper())
    if not achados:
        return None
    time.sleep(0.6)
    log = teamgamelog.TeamGameLog(
        team_id=achados["id"], season=TEMPORADA, timeout=30
    ).get_data_frames()[0]
    return log.head(N_JOGOS)


def projecao(pontos):
    pontos = np.array(pontos, dtype=float)
    pesos = np.array([DECAY ** i for i in range(len(pontos))])
    media = np.average(pontos, weights=pesos)
    desvio = np.std(pontos, ddof=1) if len(pontos) > 1 else 0.0
    return media, desvio


st.title("Análise NBA")

aba1, aba2 = st.tabs(["Pontuadores", "Total do jogo"])

with aba1:
    entrada = st.text_area(
        "Jogadores (nome completo, separados por vírgula)",
        "Luka Doncic, Nikola Jokic, Shai Gilgeous-Alexander",
    )
    if st.button("Gerar ranking", key="ranking"):
        linhas = []
        for nome in [n.strip() for n in entrada.split(",") if n.strip()]:
            jogos = jogos_jogador(nome)
            if jogos is None or jogos.empty:
                st.warning(f"Sem dados para: {nome}")
                continue
            media, desvio = projecao(jogos["PTS"])
            linhas.append({
                "Jogador": nome,
                "Projeção": round(media, 1),
                "Desvio": round(desvio, 1),
                "Faixa provável": f"{media - desvio:.0f} a {media + desvio:.0f}",
            })
        if linhas:
            df = pd.DataFrame(linhas).sort_values("Projeção", ascending=False)
            st.dataframe(df, hide_index=True, use_container_width=True)

with aba2:
    col1, col2 = st.columns(2)
    time_a = col1.text_input("Time A (sigla)", "LAL")
    time_b = col2.text_input("Time B (sigla)", "BOS")
    if st.button("Calcular total", key="total"):
        ja, jb = jogos_time(time_a), jogos_time(time_b)
        if ja is None or jb is None or ja.empty or jb.empty:
            st.warning("Não encontrei dados para um dos times. Confira a sigla.")
        else:
            media_a, _ = projecao(ja["PTS"])
            media_b, _ = projecao(jb["PTS"])
            st.metric("Total projetado", f"{media_a + media_b:.1f} pts")
            st.caption(
                f"{time_a.upper()}: {media_a:.1f} | {time_b.upper()}: {media_b:.1f}. "
                "Projeção simples pela média ponderada dos últimos jogos, "
                "sem ajuste de ritmo ou defesa."
            )

st.caption("Estimativas estatísticas, não garantia de resultado.")
