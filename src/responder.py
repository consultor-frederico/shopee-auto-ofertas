"""Etapa 3 — Lê os comentários dos posts recentes e manda o link no direct de quem pediu.

Uso: python -m src.responder
"""
import json
import os
import random
import re
import sys
import time
import unicodedata
import zlib
from datetime import datetime, timedelta, timezone

from . import cofre, config, facebook, instagram, marcas, vendas, youtube
from .garimpar import BRT, FMT, agora, carregar_fila

ARQ_RESPONDIDOS = config.PASTA_PERFIL / "respondidos.json"
DIAS_JANELA = 7                 # o Instagram só aceita resposta privada até 7 dias após o comentário
MAX_POR_EXECUCAO = 40
RESPOSTA_PUBLICA = True         # também responde no próprio comentário ("te mandei no direct")

# Palavras que pedem a oferta (o texto já chega sem acento e em minúsculas)
GATILHO = re.compile(
    r"\b(eu\s*quero|quero|queria|link|manda|mandar|me\s*passa|passa\s*o\s*link"
    r"|preco|precinho|valor|vlr|quanto\s*(custa|e|ta|sai|fica)|qnt\s*(custa|e|ta)"
    r"|onde\s*(eu\s*)?(compr\w*|acho|encontr\w*|vende)|como\s*(compr\w*|faco\s*pra\s*compr\w*)"
    r"|interess\w*|eu\s*(tb|tbm|tambem))\b")

DM_BOTAO = ("Oi! 😊 Aqui está a oferta {titulo} 👇\n"
            "Toque no botão para abrir a oferta ({loja}). Corre que preço de oferta muda rápido! 🛒\n"
            f"(link de afiliado: você paga o mesmo e ajuda a página {config.NOME_MARCA})")
TITULO_BOTAO = "🛒 Ver oferta"
NOME_LOJA = {"shopee": "Shopee", "aliexpress": "AliExpress", "mercadolivre": "Mercado Livre", **{p: m["nome"] for p, m in marcas.MARCAS.items()}}

# Plano B, se o Instagram recusar o botão
DM = ("Oi! 😊 Aqui está o link da oferta {titulo} 👇\n{link}\n\n"
      "Corre que preço de oferta muda rápido! 🛒\n"
      f"(link de afiliado — você paga o mesmo e ajuda a página {config.NOME_MARCA} a continuar garimpando)")

PUBLICAS = ["Te mandei no direct! 📩", "Enviado no seu direct! 💌", "Já está no seu direct! 😉",
            "Confere o direct, te mandei o link! 📲", "Link enviado no direct! 🛍️"]

PUBLICAS_FB = ["Te mandei no Messenger! 📩", "Enviado no seu Messenger! 💌", "Confere o Messenger, te mandei o link! 📲"]

class _Variado(list):
    """Várias versões da mesma mensagem: cada .format() sorteia uma, para não soar robô."""
    def format(self, **kw):
        return random.choice(self).format(**kw)


if config.PERFIL == "ana":   # a Ana fala do jeito dela (contas independentes), cada vez de um jeito
    _AVISO = "\n\n(é link de afiliada: você paga o mesmo e me ajuda a continuar caçando achadinhos 💚)"
    DM_BOTAO = _Variado([
        "Oiê! 💚 Olha ele aqui: {titulo} ✨\nToca no botão que abre direto na {loja}." + _AVISO,
        "Oi, amiga! Separei pra você 🥰 {titulo}\nÉ só tocar no botão pra ver na {loja}. Me conta depois se gostou!" + _AVISO,
        "Aaah, que bom que você curtiu! 😍 Tá aqui: {titulo}\nO botão abre na {loja}, mas corre que esses somem rápido." + _AVISO,
        "Prontinho! ✨ {titulo}\nToca no botão pra ver na {loja}. Espero que você goste! 💬" + _AVISO,
        "Oi! Esse tá saindo muito 💚 {titulo}\nÉ só tocar no botão que abre na {loja}." + _AVISO,
    ])
    TITULO_BOTAO = "💚 Quero ver"
    DM = _Variado([
        "Oiê! 💚 Olha ele aqui: {titulo} ✨\n{link}" + _AVISO,
        "Oi, amiga! Separei pra você 🥰 {titulo}\n{link}\nMe conta depois se gostou!" + _AVISO,
        "Aaah, que bom que você curtiu! 😍 {titulo}\n{link}\nCorre que esses somem rápido." + _AVISO,
        "Prontinho! ✨ {titulo}\n{link}\nEspero que você goste! 💬" + _AVISO,
    ])
    PUBLICAS = ["Corre no direct, te mandei! 💚", "Mandei no seu direct ✨", "Tá no seu direct, amore! 💌",
                "Olha o direct! ✨", "Te mandei lá no privado 🥰", "Já tá no seu direct, me conta se gostou! 💚",
                "Separei pra você, olha o direct 😍", "Mandei! Confere lá 💌", "Prontinho, tá no direct ✨",
                "Ai, esse é lindo né? Te mandei no direct 💚"]
else:   # Garimpo VIP: o Zé também responde cada vez de um jeito (os começos têm que estar em busca_ze.MARCAS_ROBO)
    _AVISO_ZE = f"\n\n(link de afiliado: você paga o mesmo e ajuda a página {config.NOME_MARCA})"
    DM_BOTAO = _Variado([
        "Oi! 🤠 O Zé cavou e achou: {titulo}\nToca no botão que abre direto na {loja}. Garimpo bom some rápido! ⛏️" + _AVISO_ZE,
        "Oi! 🤠 Pedido anotado, achado entregue 💎 {titulo}\nÉ só tocar no botão pra ver na {loja}." + _AVISO_ZE,
        "Prontinho! 🤠 Olha o que o Zé separou pra você: {titulo}\nO botão abre na {loja}. Corre que o preço pode mudar!" + _AVISO_ZE,
        "Aaah, boa escolha! 🤠 {titulo}\nToca no botão pra abrir na {loja}." + _AVISO_ZE,
        "Oi! 🤠 Chegou o seu achado: {titulo}\nO botão abre na {loja}. Quer mais? Comenta o que você procura no post fixado da Busca do Zé! ⛏️" + _AVISO_ZE,
    ])
    DM = _Variado([
        "Oi! 🤠 O Zé cavou e achou: {titulo}\n{link}\nGarimpo bom some rápido! ⛏️" + _AVISO_ZE,
        "Oi! 🤠 Pedido anotado, achado entregue 💎 {titulo}\n{link}" + _AVISO_ZE,
        "Prontinho! 🤠 Olha o que o Zé separou pra você: {titulo}\n{link}\nCorre que o preço pode mudar!" + _AVISO_ZE,
        "Aaah, boa escolha! 🤠 {titulo}\n{link}" + _AVISO_ZE,
    ])
    PUBLICAS = ["Te mandei no direct! 📩", "Enviado no seu direct! 💌", "Já está no seu direct! 😉",
                "Confere o direct, te mandei o link! 📲", "Link enviado no direct! 🛍️",
                "O Zé cavou e mandou no seu direct ⛏️", "Achado entregue, olha o direct! 💎",
                "Tá no seu direct, corre lá! 🤠", "Mandei no privado, confere! 📩"]


def _publica(usuario=""):
    """Resposta pública do comentário: cada vez de um jeito, e às vezes chamando a pessoa pelo @."""
    texto = random.choice(PUBLICAS)
    if usuario and random.random() < 0.4:
        return f"@{usuario} {texto}"
    return texto


# Espera "humana": o robô não responde no mesmo segundo. Cada comentário espera de 20 a ESPERA_MAX_S segundos
# (tempo fixo por comentário, calculado pelo id). A mesma rodada aguarda esse tempo e responde em seguida,
# sem deixar para a rodada de 15 min. RESPOSTA_ESPERA_MAX_S=0 desliga. Era de 1 a 6 min até 30/10/2026: o Fred
# achou demorado.
ESPERA_MIN_S = 20
ESPERA_MAX_S = max(0, int(os.getenv("RESPOSTA_ESPERA_MAX_S", "60") or 0))
PENDENTES = []   # segundos que faltam para cada comentário segurado nesta rodada


def esperando(comentario):
    """True se o comentário ainda é novo demais para o robô responder."""
    if not ESPERA_MAX_S:
        return False
    try:
        quando = datetime.strptime((comentario.get("timestamp") or "")[:19], "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return False
    espera = ESPERA_MIN_S + zlib.crc32(str(comentario.get("id", "")).encode()) % max(1, ESPERA_MAX_S - ESPERA_MIN_S + 1)
    falta = espera - (datetime.now(timezone.utc).replace(tzinfo=None) - quando).total_seconds()
    if falta > 0:
        PENDENTES.append(falta)
        return True
    return False


def _normalizar(txt):
    txt = unicodedata.normalize("NFKD", txt or "").encode("ascii", "ignore").decode()
    return txt.lower()


def pediu_link(texto):
    return bool(GATILHO.search(_normalizar(texto)))


def carregar_respondidos():
    return cofre.ler_json(ARQ_RESPONDIDOS, {})


def salvar_respondidos(dados):
    limite = (agora() - timedelta(days=DIAS_JANELA + 3)).strftime(FMT)
    dados = {k: v for k, v in dados.items() if v.get("em", "") >= limite}
    cofre.gravar_json(ARQ_RESPONDIDOS, dados, indent=2)   # trancado com DADOS_CHAVE (repo público)


def posts_ativos(fila):
    limite = agora() - timedelta(days=DIAS_JANELA)
    return [o for o in fila["ofertas"].values()
            if o.get("status") == "postado" and o.get("id_post") and o.get("postado_em")
            and datetime.strptime(o["postado_em"], FMT).replace(tzinfo=BRT) >= limite]


def responder(api=instagram):
    if not api.tem_token():
        print("⏸️  IG_ACCESS_TOKEN ainda não configurado — respostas em espera.")
        return -1
    fila = carregar_fila()
    posts = posts_ativos(fila)
    minha = None
    if api is instagram:   # 📲 respondeu um story com "quero": manda o link daquele achado
        try:
            from . import story_dm
            minha = api.conferir_conta()
            n = story_dm.responder_stories(api, minha)
            if n:
                print(f"📲 {n} links enviados por resposta de story.")
        except Exception as e:
            print(f"::warning::Respostas de story falharam: {e}")
    if config.PERFIL == "garimpo" and api is instagram:   # quadro "Você pediu, o Zé achou"
        try:
            from . import pedidos
            minha = minha or api.conferir_conta()
            n = pedidos.coletar(api, minha)
            if n:
                print(f"🙋 {n} pedidos novos nos posts do Zé.")
            n = pedidos.entregar_privados(minha["user_id"])
            if n:
                print(f"📩 {n} pedidos sensíveis entregues no direct.")
        except Exception as e:
            print(f"::warning::Pedidos do Zé falharam: {e}")
        try:   # 🔎 Busca do Zé (post fixo com #BuscaDoZe)
            from . import busca_ze
            n = busca_ze.rodar(api, minha)
            if n:
                print(f"🔎 {n} buscas do Zé entregues no direct.")
            n = busca_ze.rodar_dms(api, minha)
            if n:
                print(f"📩 {n} buscas do Zé pedidas no direct.")
        except Exception as e:
            print(f"::warning::Busca do Zé falhou: {e}")
    if config.PERFIL == "ana" and api is instagram:   # 💚 Busca da Ana (#BuscaDaAna, Reels de oferta e direct)
        try:
            from . import busca_ze
            minha = minha or api.conferir_conta()
            n = busca_ze.rodar(api, minha)
            if n:
                print(f"💚 {n} buscas da Ana entregues no direct.")
            n = busca_ze.rodar_dms(api, minha)
            if n:
                print(f"📩 {n} buscas da Ana pedidas no direct.")
        except Exception as e:
            print(f"::warning::Busca da Ana falhou: {e}")
    tops = posts_top() if api is instagram else {}   # Top 5 e carrosséis de achados (os dois perfis)
    if not posts and not tops:
        print("Nenhum post nos últimos 7 dias.")
        return -1
    minha = minha or (api.conferir_conta() if hasattr(api, "conferir_conta") else api.conta())
    respondidos = carregar_respondidos()
    busca = set()
    if config.PERFIL in ("garimpo", "ana") and api is instagram:
        try:
            from . import busca_ze
            busca = busca_ze.tomados()   # pediu OUTRO produto no Reels: a Busca do Zé já respondeu
        except Exception as e:
            print(f"⚠️  Não li os comentários da Busca do Zé: {e}")
    enviados = falhas = 0
    if tops:
        try:
            enviados += responder_top(api, minha, tops, respondidos)
        except Exception as e:
            print(f"::warning::Respostas do Top 5 falharam: {e}")
    for o in posts:
        try:
            coms = api.comentarios(o["id_post"])
        except Exception as e:
            print(f"⚠️  Comentários do post {o['id_post']}: {e}")
            continue
        for c in coms:
            cid = c["id"]
            autor = (c.get("from") or {}).get("id")
            if cid in respondidos or autor == minha["user_id"] or c.get("username") == minha.get("username"):
                continue
            if not pediu_link(c.get("text", "")) or cid in busca:
                continue
            if esperando(c):
                continue   # comentário novo demais: fica para a próxima rodada (resposta mais humana)
            usuario = c.get("username") or (c.get("from") or {}).get("username", "")
            ja_recebeu = any(r.get("post") == o["id_post"] and r.get("dm") == "ok" and autor
                             and r.get("autor") == autor for r in respondidos.values())
            if ja_recebeu:
                respondidos[cid] = {"post": o["id_post"], "oferta": o["id"], "usuario": usuario,
                                    "autor": autor, "em": agora().strftime(FMT), "dm": "repetido"}
                continue
            if enviados >= MAX_POR_EXECUCAO:
                break
            reg = {"post": o["id_post"], "oferta": o["id"], "usuario": usuario,
                   "autor": autor, "em": agora().strftime(FMT)}
            try:
                try:
                    api.resposta_privada_botao(minha["user_id"], cid, DM_BOTAO.format(titulo=o["titulo"], loja=NOME_LOJA.get(o.get("plataforma") or "shopee", "loja")),
                                               vendas.do_canal(o, "igdm"), TITULO_BOTAO)
                    reg["formato"] = "botao"
                except Exception as e:
                    print(f"   (botão recusado: {e}; enviando como texto)")
                    api.resposta_privada(minha["user_id"], cid,
                                         DM.format(titulo=o["titulo"], link=vendas.do_canal(o, "igdm")))
                    reg["formato"] = "texto"
                reg["dm"] = "ok"
                enviados += 1
                if RESPOSTA_PUBLICA:
                    try:
                        api.responder_comentario(cid, _publica(usuario))
                        reg["publica"] = "ok"
                    except Exception as e:
                        reg["publica"] = f"erro: {str(e)[:300]}"
                        print(f"::warning::Resposta pública falhou: {e}")
                print(f"📩 Link enviado para @{cofre.oculto(reg['usuario'])} — {o['titulo']}")
            except Exception as e:
                falhas += 1
                reg["dm"] = f"erro: {str(e)[:200]}"
                print(f"⚠️  DM para @{cofre.oculto(reg['usuario'])} falhou: {e}")
            respondidos[cid] = reg
            time.sleep(2)
    if config.PERFIL == "garimpo" and facebook.configurado():
        try:
            enviados += responder_facebook_top(tops, respondidos)
        except Exception as e:
            print(f"::warning::Respostas do carrossel no Facebook falharam: {e}")
        try:
            enviados += responder_facebook(posts, respondidos)
        except Exception as e:
            print(f"::warning::Respostas no Facebook falharam: {e}")
    if config.PERFIL == "garimpo" and youtube.configurado():
        try:
            enviados += responder_youtube(respondidos)
        except Exception as e:
            aviso = (" → falta o escopo youtube.force-ssl no YT_REFRESH_TOKEN"
                     if "insufficient" in str(e).lower() else "")
            print(f"::warning::Respostas no YouTube falharam{aviso}: {e}")
    salvar_respondidos(respondidos)
    print(f"🏁 {enviados} links enviados, {falhas} falhas, {len(posts)} posts verificados.")
    return enviados


def posts_top():
    """Carrosséis do Top 5 publicados nos últimos 7 dias (data/<perfil>/top.json)."""
    arq = config.PASTA_PERFIL / "top.json"
    if not arq.exists():
        return {}
    limite = (agora() - timedelta(days=DIAS_JANELA)).strftime(FMT)
    return {k: v for k, v in json.loads(arq.read_text(encoding="utf-8")).get("posts", {}).items()
            if v.get("postado_em", "") >= limite}


def numero_pedido(texto, total):
    """'QUERO 3', 'quero o 3', 'eu quero 3', '3' → 3. None se não disse qual."""
    t = _normalizar(texto)
    m = re.search(r"\b(?:quero|queria|link|manda)\D{0,6}([1-9])\b", t) or re.fullmatch(r"\s*#?([1-9])\W*", t)
    n = int(m.group(1)) if m else None
    return n if n and n <= total else None


def so_pediu_link(texto):
    """'QUERO', 'eu quero!!', 'link pf' → True. 'quero uma air fryer' → False (isso é busca)."""
    if not pediu_link(texto):
        return False
    resto = GATILHO.sub(" ", _normalizar(texto))
    palavras = [p for p in re.findall(r"[a-z]+", resto) if p not in ("pf", "pfv", "por", "favor", "o", "a", "me", "ai", "aqui", "tb", "tbm", "kkk")]
    return len(palavras) <= 1


DM_TOP_TODOS = ("Oi! 🤠 Aqui é o Zé Garimpo. Os links do {titulo}:\n\n{lista}\n\n"
                "Corre que preço de oferta muda rápido! 🛒\n"
                + (f"🔗 Os outros achados de hoje, sem precisar comentar: {config.PAGINA_BIO}\n" if config.PAGINA_BIO else "") +
                f"(links de afiliado: você paga o mesmo e ajuda a página {config.NOME_MARCA})")
if config.PERFIL == "ana":
    DM_TOP_TODOS = ("Oi! 💚 Aqui é a Ana. Os links do {titulo}:\n\n{lista}\n\n"
                    "Corre que esses somem rápido! ✨\n"
                    "(são links de afiliada: você paga o mesmo e me ajuda a continuar caçando achadinhos 💚)")


CARTAO_SUB = "R$ {preco} no post ({loja}) • link de afiliado: você paga o mesmo"


def _dm_item_top(api, minha, cid, it, n):
    """Link do item N no direct. Só cabe 1 resposta privada por comentário, e uma tentativa recusada não conta:
    primeiro o cartão com a foto do produto + botão da vitrine da bio (30/10/2026, ideia do Gemini), depois o
    botão simples, por último o texto com o link. Devolve o formato que saiu."""
    titulo = it["nome"][:60]
    link = vendas.do_canal(it, "igtop")
    loja = NOME_LOJA.get(it.get("plataforma") or "shopee", "loja")
    if it.get("imagem"):   # posts antigos não guardaram a foto no registro
        try:
            botoes = [(TITULO_BOTAO, link)]
            if config.PAGINA_BIO:
                botoes.append(("🔗 Achados de hoje", f"https://{config.PAGINA_BIO}"))
            api.resposta_privada_cartao(minha["user_id"], cid, f"{n}. {it.get('titulo') or titulo}",
                                        (CARTAO_SUB.format(preco=it["preco_fmt"], loja=loja) if it.get("preco_fmt")
                                         else f"Preço do dia no link ({loja}) • link de afiliado: você paga o mesmo"), it["imagem"], botoes)
            return "cartao"
        except Exception as e:
            print(f"   (cartão recusado: {e}; enviando com botão)")
    try:
        api.resposta_privada_botao(minha["user_id"], cid, DM_BOTAO.format(titulo=titulo, loja=loja), link, TITULO_BOTAO)
        return "botao"
    except Exception as e:
        print(f"   (botão recusado: {e}; enviando como texto)")
    api.resposta_privada(minha["user_id"], cid, DM.format(titulo=titulo, link=link))
    return "texto"


def responder_top(api, minha, tops, respondidos):
    enviados = 0
    num = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣"]
    for post_id, info in tops.items():
        itens = info.get("itens") or []
        try:
            coms = api.comentarios(post_id)
        except Exception as e:
            print(f"⚠️  Comentários do Top {post_id}: {e}")
            continue
        for c in coms:
            cid = c["id"]
            autor = (c.get("from") or {}).get("id")
            if cid in respondidos or autor == minha["user_id"] or c.get("username") == minha.get("username"):
                continue
            texto = c.get("text", "")
            n = numero_pedido(texto, len(itens))
            if not n and not so_pediu_link(texto):
                continue   # comentário comum (ou um pedido para a Busca do Zé, que ela mesma atende)
            if esperando(c):
                continue
            usuario = c.get("username") or (c.get("from") or {}).get("username", "")
            reg = {"post": post_id, "oferta": itens[n - 1]["id"] if n else "top", "usuario": usuario,
                   "autor": autor, "em": agora().strftime(FMT), "top": n or "todos"}
            try:
                if n:
                    reg["formato"] = _dm_item_top(api, minha, cid, itens[n - 1], n)
                else:   # só "QUERO": uma resposta privada por comentário → manda a lista com os 5 links
                    lista = "\n\n".join(f"{num[i]} {it['nome'][:50]} — {('R$ ' + it['preco_fmt']) if it.get('preco_fmt') else 'consulte o preço no app'}\n{vendas.do_canal(it, 'igtop')}"
                                         for i, it in enumerate(itens))
                    titulo = info.get("titulo") or ("Top 5 da semana" if info.get("tipo") == "semana" else "Top 5 do mês"
                              if info.get("tipo") == "mes" else "carrossel de achados")
                    api.resposta_privada(minha["user_id"], cid, DM_TOP_TODOS.format(titulo=titulo, lista=lista))
                    reg["formato"] = "lista"
                reg["dm"] = "ok"
                enviados += 1
                if RESPOSTA_PUBLICA:
                    try:
                        api.responder_comentario(cid, _publica(usuario))
                        reg["publica"] = "ok"
                    except Exception as e:
                        reg["publica"] = f"erro: {str(e)[:300]}"
                print(f"🏆 Top: link {n or 'de todos'} enviado para @{cofre.oculto(usuario)}")
            except Exception as e:
                reg["dm"] = f"erro: {str(e)[:200]}"
                print(f"⚠️  DM do Top para @{cofre.oculto(usuario)} falhou: {e}")
            respondidos[cid] = reg
            time.sleep(2)
    return enviados


def responder_facebook(posts, respondidos):
    """Mesmo esquema do Instagram, nos comentários dos posts da página: link pelo Messenger."""
    pagina = (os.getenv("FB_PAGE_ID") or "").strip()
    enviados = 0
    for o in posts:
        if not o.get("fb_post"):
            continue
        try:
            coms = facebook.comentarios(o["fb_post"])
        except Exception as e:
            print(f"⚠️  Comentários do Facebook {o['fb_post']}: {e}")
            continue
        for c in coms:
            cid = f"fb_{c['id']}"
            autor = (c.get("from") or {}).get("id")
            if cid in respondidos or autor == pagina or not pediu_link(c.get("message", "")):
                continue
            nome = (c.get("from") or {}).get("name", "")
            reg = {"post": o["fb_post"], "oferta": o["id"], "usuario": nome, "autor": autor,
                   "em": agora().strftime(FMT), "rede": "facebook"}
            if autor and any(r.get("post") == o["fb_post"] and r.get("dm") == "ok" and r.get("autor") == autor
                             for r in respondidos.values()):
                respondidos[cid] = dict(reg, dm="repetido")
                continue
            loja = NOME_LOJA.get(o.get("plataforma") or "shopee", "loja")
            try:
                try:
                    facebook.resposta_privada_botao(c["id"], DM_BOTAO.format(titulo=o["titulo"], loja=loja),
                                                    vendas.do_canal(o, "fbdm"), TITULO_BOTAO)
                    reg["formato"] = "botao"
                except Exception as e:
                    print(f"   (botão recusado no Facebook: {e}; enviando como texto)")
                    facebook.resposta_privada(c["id"], DM.format(titulo=o["titulo"], link=vendas.do_canal(o, "fbdm")))
                    reg["formato"] = "texto"
                reg["dm"] = "ok"
                enviados += 1
                try:
                    facebook.responder_comentario(c["id"], random.choice(PUBLICAS_FB))
                    reg["publica"] = "ok"
                except Exception as e:
                    reg["publica"] = f"erro: {str(e)[:300]}"
                print(f"📘 Link enviado no Messenger para {cofre.oculto(nome)} — {o['titulo']}")
            except Exception as e:
                reg["dm"] = f"erro: {str(e)[:200]}"
                print(f"::warning::Messenger para {cofre.oculto(nome)} falhou: {e}")
            respondidos[cid] = reg
            time.sleep(2)
    return enviados


def responder_facebook_top(tops, respondidos):
    """Carrossel de achados espelhado na página: "QUERO 2" → link do 2º no Messenger; só "QUERO" → lista."""
    pagina = (os.getenv("FB_PAGE_ID") or "").strip()
    num = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣"]
    enviados = 0
    for info in tops.values():
        fb, itens = info.get("fb_post"), info.get("itens") or []
        if not fb or not itens:
            continue
        try:
            coms = facebook.comentarios(fb)
        except Exception as e:
            print(f"⚠️  Comentários do carrossel no Facebook {fb}: {e}")
            continue
        for c in coms:
            cid = f"fb_{c['id']}"
            autor = (c.get("from") or {}).get("id")
            texto = c.get("message", "")
            if cid in respondidos or autor == pagina:
                continue
            n = numero_pedido(texto, len(itens))
            if not n and not so_pediu_link(texto):
                continue
            nome = (c.get("from") or {}).get("name", "")
            reg = {"post": fb, "oferta": itens[n - 1]["id"] if n else "top", "usuario": nome, "autor": autor,
                   "em": agora().strftime(FMT), "rede": "facebook", "top": n or "todos"}
            try:
                if n:
                    it = itens[n - 1]
                    titulo = it["nome"][:60]
                    try:
                        facebook.resposta_privada_botao(
                            c["id"], DM_BOTAO.format(titulo=titulo, loja=NOME_LOJA.get(it.get("plataforma") or "shopee", "loja")),
                            vendas.do_canal(it, "fbdm"), TITULO_BOTAO)
                        reg["formato"] = "botao"
                    except Exception as e:
                        print(f"   (botão recusado no Facebook: {e}; enviando como texto)")
                        facebook.resposta_privada(c["id"], DM.format(titulo=titulo, link=vendas.do_canal(it, "fbdm")))
                        reg["formato"] = "texto"
                else:
                    lista = "\n\n".join(f"{num[i]} {it['nome'][:50]} — {('R$ ' + it['preco_fmt']) if it.get('preco_fmt') else 'consulte o preço no app'}\n{vendas.do_canal(it, 'fbdm')}"
                                         for i, it in enumerate(itens))
                    facebook.resposta_privada(c["id"], DM_TOP_TODOS.format(titulo="carrossel de achados", lista=lista))
                    reg["formato"] = "lista"
                reg["dm"] = "ok"
                enviados += 1
                try:
                    facebook.responder_comentario(c["id"], random.choice(PUBLICAS_FB))
                    reg["publica"] = "ok"
                except Exception as e:
                    reg["publica"] = f"erro: {str(e)[:300]}"
                print(f"📘 Carrossel: link {n or 'de todos'} enviado no Messenger para {cofre.oculto(nome)}")
            except Exception as e:
                reg["dm"] = f"erro: {str(e)[:200]}"
                print(f"::warning::Messenger para {cofre.oculto(nome)} falhou: {e}")
            respondidos[cid] = reg
            time.sleep(2)
    return enviados


# No YouTube não existe direct: a resposta vai no próprio comentário, com o link da oferta.
RESPOSTA_YT = ("Oi, {nome}! 😊 Aqui está o link do {titulo} 👉 {link}\n"
               "Corre que preço de oferta muda rápido! Todos os achados também no Telegram: t.me/garimpovipofertas\n"
               f"(link de afiliado: você paga o mesmo e ajuda o {config.NOME_MARCA})")


def responder_youtube(respondidos):
    from .garimpar import carregar_fila
    por_video = {o["yt_video"]: o for o in carregar_fila()["ofertas"].values() if o.get("yt_video")}
    carrosseis = {v["yt_video"]: v for v in posts_top().values() if v.get("yt_video") and v.get("itens")}
    if not por_video and not carrosseis:
        return 0
    enviados = 0
    for c in youtube.comentarios_recentes():
        cid = f"yt_{c['id']}"
        if c["video"] in carrosseis and cid not in respondidos and c["autor_canal"] != youtube.CANAL_ID:
            enviados += responder_youtube_carrossel(c, carrosseis[c["video"]], respondidos)
            continue
        o = por_video.get(c["video"])
        if (not o or cid in respondidos or c["autor_canal"] == youtube.CANAL_ID
                or not pediu_link(c["texto"]) or not o.get("link_afiliado")):
            continue
        reg = {"post": c["video"], "oferta": o["id"], "usuario": c["autor"], "autor": c["autor_canal"],
               "em": agora().strftime(FMT), "rede": "youtube"}
        nome = (c["autor"] or "").lstrip("@").split()[0] if c["autor"] else "tudo bem"
        try:
            youtube.responder_comentario(c["id"], RESPOSTA_YT.format(nome=nome, titulo=o.get("titulo", "produto"),
                                                                   link=vendas.do_canal(o, "yt")))
            reg["dm"] = "ok"
            enviados += 1
            print(f"▶️  Link respondido no YouTube para {c['autor']} — {o.get('titulo')}")
        except Exception as e:
            reg["dm"] = f"erro: {str(e)[:200]}"
            print(f"::warning::Resposta no YouTube para {c['autor']} falhou: {e}")
        respondidos[cid] = reg
    return enviados


RESPOSTA_YT_SEM_LINK = ("Oi, {nome}! 😊 O {n}º é o {titulo}. O link tá no Instagram @{arroba}: comenta QUERO {n} "
                        "no carrossel de achados que o Zé te manda no direct na hora! 🤠 "
                        "Ofertas o dia todo no nosso Telegram (link no perfil do canal).")
RESPOSTA_YT_SEM_LINK_TODOS = ("Oi, {nome}! 😊 Os links tão no Instagram @{arroba}: comenta QUERO no carrossel de achados "
                              "que o Zé te manda todos no direct na hora! 🤠 "
                              "Ofertas o dia todo no nosso Telegram (link no perfil do canal).")
RESPOSTA_YT_LISTA = ("Oi, {nome}! 😊 Os links dos achados deste vídeo:\n{lista}\n"
                     "Corre que preço de oferta muda rápido! Mais achados no Telegram: t.me/garimpovipofertas\n"
                     f"(links de afiliado: você paga o mesmo e ajuda o {config.NOME_MARCA})")


def responder_youtube_carrossel(c, info, respondidos):
    """Short do carrossel de achados: "QUERO 2" → link do 2º; só "QUERO" → todos os links, na resposta do comentário."""
    itens = info["itens"]
    n = numero_pedido(c["texto"], len(itens))
    if not n and not so_pediu_link(c["texto"]):
        return 0
    nome = (c["autor"] or "").lstrip("@").split()[0] if c["autor"] else "tudo bem"
    # sem link: o YouTube esconde resposta automática com link (vai para "possível spam")
    if n:
        it = itens[n - 1]
        texto = RESPOSTA_YT_SEM_LINK.format(nome=nome, titulo=_curto(it.get("titulo") or it["nome"]), n=n,
                                            arroba=config.ARROBA.lstrip("@"))
    else:
        texto = RESPOSTA_YT_SEM_LINK_TODOS.format(nome=nome, arroba=config.ARROBA.lstrip("@"))
    reg = {"post": c["video"], "oferta": itens[n - 1]["id"] if n else "top", "usuario": c["autor"],
           "autor": c["autor_canal"], "em": agora().strftime(FMT), "rede": "youtube", "top": n or "todos"}
    try:
        youtube.responder_comentario(c["id"], texto)
        reg["dm"] = "ok"
        print(f"▶️  Carrossel: link {n or 'de todos'} respondido no YouTube para {c['autor']}")
    except Exception as e:
        reg["dm"] = f"erro: {str(e)[:200]}"
        print(f"::warning::Resposta no YouTube para {c['autor']} falhou: {e}")
    respondidos[f"yt_{c['id']}"] = reg
    return 1 if reg["dm"] == "ok" else 0


def _curto(nome, n=50):
    nome = " ".join(str(nome).split())
    return nome if len(nome) <= n else nome[:n].rsplit(" ", 1)[0] + "…"


if __name__ == "__main__":
    try:
        # O aviso da Meta (webhook) às vezes chega antes de o comentário aparecer na API:
        # se nada foi enviado, espera um pouco e confere de novo.
        if not responder() and not PENDENTES:
            time.sleep(20)
            responder()
        # Comentário segurado pela espera "humana": aguarda aqui mesmo e responde, em vez de esperar 15 min.
        for _ in range(2):
            if not PENDENTES:
                break
            falta = min(max(PENDENTES), ESPERA_MAX_S) + 5
            PENDENTES.clear()
            print(f"⏳ Comentário novo: respondendo em {falta:.0f} s (espera humana).")
            time.sleep(falta)
            responder()
    except Exception as e:
        print(f"::error::{e}")
        sys.exit(1)
