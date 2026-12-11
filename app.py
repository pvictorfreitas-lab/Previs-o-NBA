import datetime as dt

import numpy as np
import requests
import streamlit as st

BASE = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard"
FUSO_BR = dt.timezone(dt.timedelta(hours=-3))

st.set_page_config(page_title="Jogos NBA", layout="centered")


@st.cache_data(ttl=600, show_spinner=False)
def placar(dia):
    r = requests.get(BASE, params={"dates": dia.strftime("%Y%m%d")}, timeout=20)
    r.raise_for_status()
    return r.json().get("events", [])


@st.cache_data(ttl=3600, show_spinner="Calculando médias dos últimos jogos...")
def medias_recentes(dias=30, n=10):
    hoje = dt.date.today()
    pontos = {}
    for i in range(1, dias + 1):  # do jogo mais recente para o mais antigo
        for ev in placar(hoje - dt.timedelta(days=i)):
            comp = ev["competitions"][0]
            if not comp["status"]["type"]["completed"]:
                continue
            for c in comp["competitors"]:
                sigla = c["team"]["abbreviation"]
                pontos.setdefault(sigla, []).append(float(c["score"]))
    return {t: float(np.mean(v[:n])) for t, v in pontos.items() if v}


def jogos(dia):
    lista = []
    for ev in placar(dia):
        comp = ev["competitions"][0]
        lado = {c["homeAway"]: c for c in comp["competitors"]}
        casa, fora = lado["home"], lado["away"]
        odds = comp.get("odds") or [{}]
        hora = dt.datetime.fromisoformat(
            ev["date"].replace("Z", "+00:00")
        ).astimezone(FUSO_BR)
        estado = comp["status"]["type"]["state"]
        lista.append({
            "hora": hora.strftime("%H:%M"),
            "fora": fora["team"]["abbreviation"],
            "casa": casa["team"]["abbreviation"],
            "placar": "" if estado == "pre" else f'{fora["score"]} x {casa["score"]}',
            "status": ev["status"]["type"]["shortDetail"],
            "linha": odds[0].get("overUnder"),
        })
    return lista


st.title("Jogos da NBA")
st.caption("Horários em Brasília. Estimativas estatísticas, não garantia de resultado.")

medias = medias_recentes()
hoje = dt.date.today()
dias = st.slider("Quantos dias mostrar", 1, 7, 3)

for k in range(dias):
    dia = hoje + dt.timedelta(days=k)
    st.subheader(dia.strftime("%d/%m/%Y"))
    partidas = jogos(dia)
    if not partidas:
        st.write("Sem jogos.")
    for p in partidas:
        st.markdown(f"**{p['fora']} @ {p['casa']}**: {p['hora']}")
        linha = f"Linha da casa: {p['linha']}" if p["linha"] else "Linha indisponível"
        st.caption(f"{p['status']}  {p['placar']}  |  {linha}")
        if p["casa"] in medias and p["fora"] in medias:
            proj = medias[p["casa"]] + medias[p["fora"]]
            st.write(f"Projeção do total: {proj:.1f} pts")
