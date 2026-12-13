import datetime as dt
import os

import numpy as np
import pandas as pd
import requests
import streamlit as st

BASE = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard"
BASE_FUT = (
    "https://site.api.espn.com/apis/site/v2/sports/soccer/{liga}/scoreboard"
)

LIGAS_FUTEBOL = {
    "Brasileirão Série A": "bra.1",
    "Campeonato Paulista": "bra.camp.paulista",
    "Copa do Brasil": "bra.copa_do_brasil",
    "Libertadores": "conmebol.libertadores",
    "Premier League": "eng.1",
    "Serie A (Itália)": "ita.1",
    "La Liga": "esp.1",
    "Bundesliga": "ger.1",
}

FUSO_BR = dt.timezone(dt.timedelta(hours=-3))
REG = "previsoes.csv"
COLS = ["game_id", "data_jogo", "jogo", "projecao", "linha", "registrado_em"]

REG_FUT = "previsoes_futebol.csv"
COLS_FUT = [
    "game_id",
    "liga",
    "data_jogo",
    "jogo",
    "proj_escanteios",
    "proj_cartoes",
    "registrado_em",
]

st.set_page_config(page_title="Previsões NBA & Futebol", layout="centered")


# ==========================================
# FUNÇÕES DA NBA (INALTERADAS)
# ==========================================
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
        hora = (
            dt.datetime.fromisoformat(ev["date"].replace("Z", "+00:00"))
            .astimezone(FUSO_BR)
            .strftime("%H:%M")
        )
        odds = comp.get("odds") or [{}]
        linha = odds[0].get("overUnder")

        ja = registro[registro["game_id"] == game_id]
        if not ja.empty:
            proj_pre = float(ja.iloc[0]["projecao"])
        else:
            proj_pre = projecao_para(historico, casa, fora)

        item = {
            "Jogo": f"{fora} @ {casa}",
            "Horário": hora,
            "Status": ev["status"]["type"]["shortDetail"],
            "Placar": "-",
            "Projeção Pré": (
                f"{proj_pre:.1f}" if proj_pre is not None else "-"
            ),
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
                    "registrado_em": dt.datetime.now(FUSO_BR).strftime(
                        "%d/%m/%Y %H:%M"
                    ),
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

            item["Placar"] = (
                f"{int(pts_fora)} x {int(pts_casa)} ({int(pts_atual)})"
            )
            proj_live = projecao_ao_vivo(pts_atual, proj_pre, ev["status"])
            if proj_live is not None:
                item["Projeção Ao Vivo"] = f"{proj_live:.1f}"
                sug, diff_fmt = sugerir_lado(proj_live, linha, margem_minima)
                item["Sugestão"] = sug
                item["Diff"] = diff_fmt

        else:
            pts_fora = int(float(lado["away"]["score"]))
            pts_casa = int(float(lado["home"]["score"]))
            item["Placar"] = (
                f"{pts_fora} x {pts_casa} ({pts_fora + pts_casa})"
            )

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

                if sugestao in ("OVER", "UNDER") and lado_real in (
                    "OVER",
                    "UNDER",
                ):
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


# ==========================================
# FUNÇÕES DO FUTEBOL (ESCANTEIOS E CARTÕES)
# ==========================================
@st.cache_data(ttl=60, show_spinner=False)
def placar_fut_recente(liga_slug, dia):
    url = BASE_FUT.format(liga=liga_slug)
    r = requests.get(url, params={"dates": dia.strftime("%Y%m%d")}, timeout=20)
    if r.status_code == 404:
        return []
    r.raise_for_status()
    return r.json().get("events", [])


@st.cache_data(ttl=86400, show_spinner=False)
def placar_fut_passado(liga_slug, dia):
    url = BASE_FUT.format(liga=liga_slug)
    r = requests.get(url, params={"dates": dia.strftime("%Y%m%d")}, timeout=20)
    if r.status_code == 404:
        return []
    r.raise_for_status()
    return r.json().get("events", [])


def obter_placar_futebol(liga_slug, dia):
    hoje_br = dt.datetime.now(FUSO_BR).date()
    if dia >= hoje_br - dt.timedelta(days=1):
        return placar_fut_recente(liga_slug, dia)
    return placar_fut_passado(liga_slug, dia)


def extrair_stats_futebol(competitor, peso_vermelho=2.0):
    stats_map = {}
    for s in competitor.get("statistics", []):
        try:
            stats_map[s["name"]] = float(s["displayValue"])
        except (ValueError, TypeError, KeyError):
            pass

    escanteios = stats_map.get("wonCorners")
    amarelos = stats_map.get("yellowCards", 0.0)
    vermelhos = stats_map.get("redCards", 0.0)
    cartoes = (amarelos + vermelhos * peso_vermelho) if stats_map else None
    return escanteios, cartoes


def jogos_finalizados_futebol(liga_slug, antes_de, dias=75, peso_vermelho=2.0):
    jogos = []
    for i in range(dias, 0, -1):
        d = antes_de - dt.timedelta(days=i)
        for ev in obter_placar_futebol(liga_slug, d):
            comp = ev["competitions"][0]
            if not comp["status"]["type"]["completed"]:
                continue
            lado = {c["homeAway"]: c for c in comp["competitors"]}
            esc_casa, cart_casa = extrair_stats_futebol(
                lado["home"], peso_vermelho
            )
            esc_fora, cart_fora = extrair_stats_futebol(
                lado["away"], peso_vermelho
            )

            if esc_casa is None or esc_fora is None:
                continue

            jogos.append({
                "casa": lado["home"]["team"]["abbreviation"],
                "fora": lado["away"]["team"]["abbreviation"],
                "esc_casa": esc_casa,
                "esc_fora": esc_fora,
                "cart_casa": cart_casa if cart_casa is not None else 0.0,
                "cart_fora": cart_fora if cart_fora is not None else 0.0,
            })
    return jogos


def estatisticas_mando_futebol(historico, sigla, mando, prefixo, n=6):
    campo_casa = f"{prefixo}_casa"
    campo_fora = f"{prefixo}_fora"

    favor_mando, contra_mando = [], []
    favor_geral, contra_geral = [], []

    for j in historico:
        if j["casa"] == sigla:
            favor_geral.append(j[campo_casa])
            contra_geral.append(j[campo_fora])
            if mando == "casa":
                favor_mando.append(j[campo_casa])
                contra_mando.append(j[campo_fora])
        elif j["fora"] == sigla:
            favor_geral.append(j[campo_fora])
            contra_geral.append(j[campo_casa])
            if mando == "fora":
                favor_mando.append(j[campo_fora])
                contra_mando.append(j[campo_casa])

    if len(favor_mando) >= 2:
        return float(np.mean(favor_mando[-n:])), float(
            np.mean(contra_mando[-n:])
        )
    if len(favor_geral) >= 2:
        return float(np.mean(favor_geral[-n:])), float(
            np.mean(contra_geral[-n:])
        )
    return None, None


def projecao_futebol(historico, casa, fora):
    esc_c_fav, esc_c_con = estatisticas_mando_futebol(
        historico, casa, "casa", "esc"
    )
    esc_f_fav, esc_f_con = estatisticas_mando_futebol(
        historico, fora, "fora", "esc"
    )

    if None not in (esc_c_fav, esc_c_con, esc_f_fav, esc_f_con):
        esp_esc_casa = (esc_c_fav + esc_f_con) / 2.0
        esp_esc_fora = (esc_f_fav + esc_c_con) / 2.0
        proj_esc = esp_esc_casa + esp_esc_fora
    else:
        proj_esc = None

    cart_c_fav, cart_c_con = estatisticas_mando_futebol(
        historico, casa, "casa", "cart"
    )
    cart_f_fav, cart_f_con = estatisticas_mando_futebol(
        historico, fora, "fora", "cart"
    )

    if None not in (cart_c_fav, cart_c_con, cart_f_fav, cart_f_con):
        esp_cart_casa = (cart_c_fav + cart_f_con) / 2.0
        esp_cart_fora = (cart_f_fav + cart_c_con) / 2.0
        proj_cart = esp_cart_casa + esp_cart_fora
    else:
        proj_cart = None

    return proj_esc, proj_cart


def projecao_ao_vivo_futebol(atual, proj_pre, status_obj):
    if proj_pre is None or atual is None:
        return None
    minuto = float(status_obj.get("clock", 0.0)) / 60.0
    if minuto > 130:
        minuto = minuto / 60.0
    minuto = max(0.0, min(90.0, minuto))
    fracao_restante = max(0.0, (90.0 - minuto) / 90.0)
    return atual + (proj_pre * fracao_restante)


def carregar_registro_futebol():
    if os.path.exists(REG_FUT):
        return pd.read_csv(REG_FUT, dtype=str, keep_default_na=False)
    return pd.DataFrame(columns=COLS_FUT)


def gravar_registro_futebol(df):
    df.to_csv(REG_FUT, index=False)


def jogos_futebol_do_dia(
    liga_nome,
    liga_slug,
    d,
    registro,
    linha_esc,
    linha_cart,
    margem_esc=1.0,
    margem_cart=0.5,
    peso_vermelho=2.0,
):
    eventos = obter_placar_futebol(liga_slug, d)
    if not eventos:
        return [], registro

    historico = jogos_finalizados_futebol(
        liga_slug, d, peso_vermelho=peso_vermelho
    )
    linhas = []
    mudou = False

    for ev in eventos:
        comp = ev["competitions"][0]
        lado = {c["homeAway"]: c for c in comp["competitors"]}
        casa = lado["home"]["team"]["abbreviation"]
        fora = lado["away"]["team"]["abbreviation"]
        game_id = str(ev["id"])
        estado = comp["status"]["type"]["state"]
        hora = (
            dt.datetime.fromisoformat(ev["date"].replace("Z", "+00:00"))
            .astimezone(FUSO_BR)
            .strftime("%H:%M")
        )

        ja = registro[registro["game_id"] == game_id]
        if not ja.empty:
            linha_reg = ja.iloc[0]
            raw_esc = linha_reg["proj_escanteios"]
            raw_cart = linha_reg["proj_cartoes"]
            proj_esc = float(raw_esc) if raw_esc else None
            proj_cart = float(raw_cart) if raw_cart else None
        else:
            proj_esc, proj_cart = projecao_futebol(historico, casa, fora)

        item = {
            "Liga": liga_nome,
            "Jogo": f"{casa} x {fora}",
            "Horário": hora,
            "Status": ev["status"]["type"]["shortDetail"],
            "Placar": "-",
            "Esc. Atual": "-",
            "Proj. Esc.": (
                f"{proj_esc:.1f}" if proj_esc is not None else "-"
            ),
            "Sug. Esc.": "-",
            "Cart. Atual": "-",
            "Proj. Cart.": (
                f"{proj_cart:.1f}" if proj_cart is not None else "-"
            ),
            "Sug. Cart.": "-",
        }

        if estado == "pre":
            if ja.empty and (proj_esc is not None or proj_cart is not None):
                nova = pd.DataFrame([{
                    "game_id": game_id,
                    "liga": liga_slug,
                    "data_jogo": d.isoformat(),
                    "jogo": f"{casa} x {fora}",
                    "proj_escanteios": (
                        f"{proj_esc:.1f}" if proj_esc is not None else ""
                    ),
                    "proj_cartoes": (
                        f"{proj_cart:.1f}" if proj_cart is not None else ""
                    ),
                    "registrado_em": dt.datetime.now(FUSO_BR).strftime(
                        "%d/%m/%Y %H:%M"
                    ),
                }])
                registro = pd.concat([registro, nova], ignore_index=True)
                mudou = True

            sug_e, _ = sugerir_lado(proj_esc, linha_esc, margem_esc)
            sug_c, _ = sugerir_lado(proj_cart, linha_cart, margem_cart)
            item["Sug. Esc."] = sug_e
            item["Sug. Cart."] = sug_c

        elif estado == "in":
            gols_c = int(float(lado["home"]["score"]))
            gols_f = int(float(lado["away"]["score"]))
            item["Placar"] = f"{gols_c} x {gols_f}"

            esc_c, cart_c = extrair_stats_futebol(lado["home"], peso_vermelho)
            esc_f, cart_f = extrair_stats_futebol(lado["away"], peso_vermelho)

            if esc_c is not None and esc_f is not None:
                esc_atual = esc_c + esc_f
                item["Esc. Atual"] = int(esc_atual)
                live_esc = projecao_ao_vivo_futebol(
                    esc_atual, proj_esc, ev["status"]
                )
                if live_esc is not None:
                    item["Proj. Esc."] = f"{live_esc:.1f}"
                    sug_e, _ = sugerir_lado(live_esc, linha_esc, margem_esc)
                    item["Sug. Esc."] = sug_e

            if cart_c is not None and cart_f is not None:
                cart_atual = cart_c + cart_f
                item["Cart. Atual"] = int(cart_atual)
                live_cart = projecao_ao_vivo_futebol(
                    cart_atual, proj_cart, ev["status"]
                )
                if live_cart is not None:
                    item["Proj. Cart."] = f"{live_cart:.1f}"
                    sug_c, _ = sugerir_lado(live_cart, linha_cart, margem_cart)
                    item["Sug. Cart."] = sug_c

        else:
            gols_c = int(float(lado["home"]["score"]))
            gols_f = int(float(lado["away"]["score"]))
            item["Placar"] = f"{gols_c} x {gols_f}"
            esc_c, cart_c = extrair_stats_futebol(lado["home"], peso_vermelho)
            esc_f, cart_f = extrair_stats_futebol(lado["away"], peso_vermelho)
            if esc_c is not None and esc_f is not None:
                item["Esc. Atual"] = int(esc_c + esc_f)
            if cart_c is not None and cart_f is not None:
                item["Cart. Atual"] = int(cart_c + cart_f)

        linhas.append(item)

    if mudou:
        gravar_registro_futebol(registro)
    return linhas, registro

def conferir_futebol(
    liga_nome,
    liga_slug,
    dia,
    registro,
    linha_esc,
    linha_cart,
    margem_esc=1.0,
    margem_cart=0.5,
    peso_vermelho=2.0,
):
    eventos = obter_placar_futebol(liga_slug, dia)
    if not eventos:
        return []

    historico = jogos_finalizados_futebol(
        liga_slug, dia, peso_vermelho=peso_vermelho
    )
    linhas = []

    for ev in eventos:
        comp = ev["competitions"][0]
        if not comp["status"]["type"]["completed"]:
            continue
        lado = {c["homeAway"]: c for c in comp["competitors"]}
        casa = lado["home"]["team"]["abbreviation"]
        fora = lado["away"]["team"]["abbreviation"]
        game_id = str(ev["id"])

        esc_c, cart_c = extrair_stats_futebol(lado["home"], peso_vermelho)
        esc_f, cart_f = extrair_stats_futebol(lado["away"], peso_vermelho)
        if esc_c is None or esc_f is None:
            continue

        real_esc = esc_c + esc_f
        real_cart = (cart_c or 0.0) + (cart_f or 0.0)

        reg = registro[registro["game_id"] == game_id]
        if not reg.empty and reg.iloc[0]["proj_escanteios"]:
            linha_reg = reg.iloc[0]
            proj_esc = float(linha_reg["proj_escanteios"])
            raw_cart = linha_reg["proj_cartoes"]
            proj_cart = float(raw_cart) if raw_cart else None
            origem = "registrada antes"
        else:
            proj_esc, proj_cart = projecao_futebol(historico, casa, fora)
            origem = "reconstruída"

        if proj_esc is None:
            continue

        sug_e, _ = sugerir_lado(proj_esc, linha_esc, margem_esc)
        sug_c, _ = sugerir_lado(proj_cart, linha_cart, margem_cart)

        if real_esc > linha_esc:
            res_e = "OVER"
        elif real_esc < linha_esc:
            res_e = "UNDER"
        else:
            res_e = "Push"

        if real_cart > linha_cart:
            res_c = "OVER"
        elif real_cart < linha_cart:
            res_c = "UNDER"
        else:
            res_c = "Push"

        if sug_e in ("OVER", "UNDER") and res_e != "Push":
            acertou_e = "Sim" if sug_e == res_e else "Não"
        else:
            acertou_e = "-"

        if sug_c in ("OVER", "UNDER") and res_c != "Push":
            acertou_c = "Sim" if sug_c == res_c else "Não"
        else:
            acertou_c = "-"

        linhas.append({
            "Liga": liga_nome,
            "Jogo": f"{casa} x {fora}",
            "Origem": origem,
            "Proj. Esc.": round(proj_esc, 1),
            "Real Esc.": int(real_esc),
            "Sug. Esc.": sug_e,
            "Acerto Esc.": acertou_e,
            "Proj. Cart.": (
                round(proj_cart, 1) if proj_cart is not None else "-"
            ),
            "Real Cart.": int(real_cart),
            "Sug. Cart.": sug_c,
            "Acerto Cart.": acertou_c,
        })
    return linhas


def filtrar_sugestoes_futebol(df):
    """Mantém apenas linhas que tenham sugestão OVER ou UNDER em Escanteios ou Cartões."""
    sinais = {"OVER", "UNDER"}
    mask = df["Sug. Esc."].isin(sinais) | df["Sug. Cart."].isin(sinais)
    return df[mask]


# ==========================================
# INTERFACE
# ==========================================
st.title("Previsões NBA & Futebol")
modalidade = st.radio(
    "Esporte", ["NBA", "Futebol (Escanteios e Cartões)"], horizontal=True
)

if modalidade == "NBA":
    aba1, aba2 = st.tabs(["Hoje e próximos", "Conferir passados"])

    with aba1:
        col1, col2 = st.columns([3, 1])
        with col1:
            st.caption(
                "Horários em Brasília. Sugestões baseadas na projeção vs. linha."
            )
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
                st.dataframe(
                    pd.DataFrame(lista), hide_index=True, use_container_width=True
                )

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
                linhas = conferir(
                    dia, carregar_registro(), margem_minima=margem_aba2
                )
            if not linhas:
                st.info("Nenhum jogo finalizado nesse dia.")
            else:
                df = pd.DataFrame(linhas)
                st.dataframe(df, hide_index=True, use_container_width=True)
                st.metric(
                    "Erro médio absoluto", f"{df['Erro'].abs().mean():.1f} pts"
                )

                avaliados = df[df["Acertou"].isin(["Sim", "Não"])]
                if len(avaliados):
                    acertos = (avaliados["Acertou"] == "Sim").sum()
                    taxa = (acertos / len(avaliados)) * 100
                    st.metric(
                        "Taxa de acerto (sugestões filtradas)",
                        f"{acertos} de {len(avaliados)} ({taxa:.1f}%)",
                    )

else:
    opcoes_ligas = ["Todos os campeonatos"] + list(LIGAS_FUTEBOL.keys())
    col_l, col_b = st.columns([3, 1])
    with col_l:
        liga_selecionada = st.selectbox("Campeonato", opcoes_ligas)
    with col_b:
        st.write("")
        if st.button("Atualizar placar", key="upd_fut"):
            placar_fut_recente.clear()
            st.rerun()

    apenas_sinais = st.checkbox(
        "Mostrar apenas jogos com sugestão OVER ou UNDER",
        value=False,
        key="apenas_sinais_fut",
    )

    ligas_alvo = (
        list(LIGAS_FUTEBOL.items())
        if liga_selecionada == "Todos os campeonatos"
        else [(liga_selecionada, LIGAS_FUTEBOL[liga_selecionada])]
    )

    with st.expander(
        "Linhas de referência (Escanteios e Cartões)", expanded=True
    ):
        c1, c2, c3 = st.columns(3)
        with c1:
            linha_esc = st.number_input("Linha Escanteios", 4.5, 16.5, 9.5, 0.5)
            margem_esc = st.number_input("Margem Esc.", 0.0, 5.0, 1.0, 0.5)
        with c2:
            linha_cart = st.number_input("Linha Cartões", 1.5, 9.5, 4.5, 0.5)
            margem_cart = st.number_input("Margem Cart.", 0.0, 3.0, 0.5, 0.5)
        with c3:
            peso_vermelho = st.selectbox(
                "Peso Cartão Vermelho", [2.0, 1.0], index=0
            )

    aba_f1, aba_f2 = st.tabs(["Hoje e próximos", "Conferir passados"])

    with aba_f1:
        st.caption(
            "Projeção cruza desempenho em casa vs. fora (conquistados e "
            "cedidos nos últimos jogos)."
        )
        registro_fut = carregar_registro_futebol()
        hoje = dt.datetime.now(FUSO_BR).date()
        for d in [hoje, hoje + dt.timedelta(days=1)]:
            st.subheader(d.strftime("%d/%m/%Y"))
            lista_dia = []
            with st.spinner("Buscando estatísticas..."):
                for nome_l, slug_l in ligas_alvo:
                    itens, registro_fut = jogos_futebol_do_dia(
                        nome_l,
                        slug_l,
                        d,
                        registro_fut,
                        linha_esc=linha_esc,
                        linha_cart=linha_cart,
                        margem_esc=margem_esc,
                        margem_cart=margem_cart,
                        peso_vermelho=peso_vermelho,
                    )
                    lista_dia.extend(itens)

            if not lista_dia:
                st.write("Sem jogos.")
            else:
                df_dia = pd.DataFrame(lista_dia).sort_values(
                    by=["Horário", "Liga"]
                )
                if apenas_sinais:
                    df_dia = filtrar_sugestoes_futebol(df_dia)
                if df_dia.empty:
                    st.write(
                        "Nenhum jogo com sugestão OVER ou UNDER neste dia."
                    )
                else:
                    st.dataframe(
                        df_dia, hide_index=True, use_container_width=True
                    )

    with aba_f2:
        hoje = dt.datetime.now(FUSO_BR).date()
        dia_f = st.date_input(
            "Dia dos jogos", hoje - dt.timedelta(days=1), key="dia_fut"
        )
        if st.button("Conferir", key="conf_fut"):
            lista_conf = []
            with st.spinner("Calculando..."):
                reg_atual = carregar_registro_futebol()
                for nome_l, slug_l in ligas_alvo:
                    itens = conferir_futebol(
                        nome_l,
                        slug_l,
                        dia_f,
                        reg_atual,
                        linha_esc=linha_esc,
                        linha_cart=linha_cart,
                        margem_esc=margem_esc,
                        margem_cart=margem_cart,
                        peso_vermelho=peso_vermelho,
                    )
                    lista_conf.extend(itens)

            if not lista_conf:
                st.info("Nenhum jogo finalizado com estatísticas nesse dia.")
            else:
                df = pd.DataFrame(lista_conf)
                if apenas_sinais:
                    df = filtrar_sugestoes_futebol(df)
                if df.empty:
                    st.info(
                        "Nenhum jogo com sugestão OVER ou UNDER nesse dia."
                    )
                else:
                    st.dataframe(df, hide_index=True, use_container_width=True)

                    m1, m2 = st.columns(2)
                    av_esc = df[df["Acerto Esc."].isin(["Sim", "Não"])]
                    if len(av_esc):
                        ac_e = (av_esc["Acerto Esc."] == "Sim").sum()
                        pct_e = (ac_e / len(av_esc)) * 100
                        m1.metric(
                            "Acerto Escanteios",
                            f"{ac_e}/{len(av_esc)} ({pct_e:.1f}%)",
                        )

                    av_cart = df[df["Acerto Cart."].isin(["Sim", "Não"])]
                    if len(av_cart):
                        ac_c = (av_cart["Acerto Cart."] == "Sim").sum()
                        pct_c = (ac_c / len(av_cart)) * 100
                        m2.metric(
                            "Acerto Cartões",
                            f"{ac_c}/{len(av_cart)} ({pct_c:.1f}%)",
                        )
