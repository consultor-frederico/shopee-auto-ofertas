"""🛍️ Carrossel de Achados — vários produtos num post só, abrindo com um vídeo do Zé (Garimpo VIP) ou da Ana
(Ana Novo Achados). No Garimpo, o carrossel da tarde abre com a capa de produto (ver capa_de_produto).

Slides (1080x1350): 1) vídeo deles com o título por cima → 2) a 5) produtos numerados (a mesma arte do
feed de cada conta, com o número) → último) chamada para comentar e seguir.
Quem comenta "QUERO 2" recebe o link do 2º; só "QUERO" recebe a lista com todos (ver responder.responder_top,
que lê o registro em data/<perfil>/top.json).

Uso:
  python -m src.achados preparar   → escolhe os produtos e gera os slides em site/midia/achados/
  python -m src.achados publicar   → publica o carrossel (precisa do PAGES_URL) e marca as ofertas como postadas
  python -m src.achados previa     → só gera os slides em data/relatorios/achados/ (não posta, não confere preço)
"""
import json
import os
import random
import shutil
import subprocess
import sys
import time
from datetime import timedelta

from PIL import Image, ImageDraw

from . import achados_artes as artes, aliexpress, config, imagem, instagram, linhas, marcas, numeros, tiktok_kit, vitrine
from .mercadolivre import preco_txt as _preco_txt
from .garimpar import FMT, agora, carregar_fila, salvar_fila

ANA = config.PERFIL == "ana"
QTD = max(3, min(5, int(os.getenv("ACHADOS_QTD", "4") or 4)))
MINIMO = max(2, int(os.getenv("ACHADOS_MINIMO", "3") or 3))
TEMATICO = os.getenv("ACHADOS_TEMATICO", "1") != "0"   # 01/01/2027: carrossel de um tema só (0 = mistura como antes)
L, A = 1080, 1350
PASTA_SITE = config.RAIZ / "site"
ARQ_PROXIMO = config.PASTA_PERFIL / "achados_proximo.json"
ARQ_ESTADO = config.PASTA_PERFIL / "achados.json"
ARQ_TOP = config.PASTA_PERFIL / "top.json"   # o responder lê daqui (mesmo formato do Top 5)
NUM = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣"]


def _saida(chave, valor):
    if os.getenv("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as fh:
            fh.write(f"{chave}={valor}\n")


# ---------------------------------------------------------------- o que entra
NOMES_LOJA = {"shopee": "Shopee", "mercadolivre": "Mercado Livre", "aliexpress": "AliExpress"}


def loja_do_carrossel():
    """ACHADOS_LOJA = shopee | mercadolivre | aliexpress → carrossel só daquela loja; vazio/geral = misturado."""
    loja = (os.getenv("ACHADOS_LOJA") or "").strip().lower()
    if loja == "mercadolivre":
        from . import mercadolivre
        if not mercadolivre.ativo():   # 18/12/2026: ML desligado → o carrossel sai misturado (outras lojas)
            print("🛑 Mercado Livre desligado: carrossel de hoje sai com as outras lojas.")
            os.environ["ACHADOS_LOJA"] = ""
            return ""
    return loja if loja in NOMES_LOJA else ""


def _da_loja(o, loja):
    return (o.get("plataforma") or "shopee") == loja


def _reserva_ml(fila, ja):
    """12/12/2026: ofertas do ML pendentes que não chegaram ao uau do Instagram, mas passam na régua do Telegram
    (uau do Telegram, foto aprovada quando o Gemini olhou, nicho do perfil, sem repetir família da semana)."""
    from . import postar, variedade
    semana = variedade.familias_recentes(fila, "postado_em", horas=config.DIAS_FAMILIA_INSTAGRAM * 24)
    reserva = [o for o in postar._validos(fila)
               if o.get("plataforma") == "mercadolivre" and o["id"] not in ja
               and not o.get("video_manual") and not o.get("pedido") and not o.get("so_telegram")
               and o.get("categoria") in config.NICHO and "gancho" in o
               and (o.get("foto_nota") is None or o["foto_nota"] >= config.FOTO_MINIMA)
               and variedade.diferenciado(o) and variedade.familia(o) not in semana]
    return sorted(reserva, key=lambda o: o.get("pontos", 0), reverse=True)


def escolher(fila, conferir=True, so_especiais=False, tematico=None):
    """QTD ofertas de tipos diferentes (nada de dois espelhos no mesmo carrossel), com foto e preço conferidos.
    Primeiro tenta uma de cada categoria; se faltar, completa com a mesma categoria.
    🏷️ Camadas (src/camadas.py): os ⭐ especiais vêm primeiro (o 1º é a capa) e os conhecidos só completam, no máximo
    camadas.CONHECIDOS_POR_CARROSSEL. so_especiais=True (Reels do Zé) deixa os conhecidos de fora."""
    from . import camadas, postar, precos, variedade
    lista = [o for o in postar.candidatos_ordenados(fila) if not o.get("video_manual") and not o.get("pedido")]
    loja = loja_do_carrossel()
    if loja:   # 🏪 carrossel de uma loja só (08/11/2026, pedido do Fred): 1 por dia de cada loja + 1 geral
        lista = [o for o in lista if _da_loja(o, loja)]
        print(f"🏪 Carrossel só {NOMES_LOJA[loja]}: {len(lista)} candidatos na fila")
        if len(lista) < MINIMO and loja == "mercadolivre":
            # 12/12/2026 (Fred): no dia do Mercado Livre o carrossel sai com o ML, mesmo sem preço na API
            # ("Consulte o preço no app"). Se faltar achado com uau de Instagram, completa com os do ML que já
            # passaram na régua do Telegram, antes de virar carrossel misturado.
            extra = _reserva_ml(fila, {o["id"] for o in lista})
            lista += extra
            print(f"🛒 Completei com {len(extra)} do Mercado Livre na régua do Telegram: {len(lista)} candidatos")
        if len(lista) < MINIMO:   # 27/11/2026: com o ML parado (API 403) o dia dele ficava sem post nenhum (IG e TikTok)
            os.environ["ACHADOS_LOJA"] = ""   # vira carrossel geral (postar.candidatos_ordenados também lê a variável)
            nome, loja = NOMES_LOJA[loja], ""
            lista = [o for o in postar.candidatos_ordenados(fila) if not o.get("video_manual") and not o.get("pedido")]
            print(f"↩️  Poucos da {nome}: o carrossel de hoje sai misturado ({len(lista)} candidatos)")
    if camadas.ligado():
        lista = [o for o in lista if camadas.especial(o)] + ([] if so_especiais else [o for o in lista if not camadas.especial(o)])
    itens, familias, categorias, ids = [], set(), set(), set()
    shark = False
    vagas_ae = aliexpress.vagas_hoje(fila, "postado_em", config.ALIEXPRESS_POR_DIA_INSTAGRAM, agora().strftime("%Y-%m-%d"))
    from . import mercadolivre
    vagas_ml = mercadolivre.vagas_hoje(fila, "postado_em", config.MERCADOLIVRE_POR_DIA_INSTAGRAM, agora().strftime("%Y-%m-%d"))
    if loja:   # o carrossel da loja não gasta (nem respeita) a cota diária do carrossel geral
        vagas_ae = vagas_ml = 99

    def tentar(o, so_categoria_nova):
        nonlocal shark, vagas_ae, vagas_ml
        fam = variedade.familia(o)
        if o["id"] in ids or fam in familias or (marcas.eh_marca(o) and shark):
            return
        if o.get("plataforma") == "aliexpress" and vagas_ae <= 0:   # 🌎 internacional: no máximo 2 por dia
            return
        if o.get("plataforma") == "mercadolivre" and vagas_ml <= 0:   # Mercado Livre: no máximo 2 por dia
            return
        if so_categoria_nova and o.get("categoria") in categorias:
            return
        if (camadas.ligado() and not loja and not camadas.especial(o)
                and sum(not camadas.especial(it["oferta"]) for it in itens) >= camadas.CONHECIDOS_POR_CARROSSEL):
            return   # 🏷️ conhecido só completa: o destaque é dos especiais
        if conferir:
            situacao = precos.conferir(o)
            if situacao in ("sumiu", "subiu"):
                o["status"] = "descartado"
                o["motivo"] = "produto fora do ar" if situacao == "sumiu" else "preço subiu desde o garimpo"
                print(f"🗑️  {o.get('titulo')}: {o['motivo']} — pulando.")
                ids.add(o["id"])
                return
        try:
            foto = imagem._baixar_foto(o["imagem"])
        except Exception as e:
            print(f"⚠️  Foto de {o['id']} não baixou ({e}); tentando outra oferta.")
            ids.add(o["id"])
            return
        itens.append({"oferta": o, "foto": foto})
        ids.add(o["id"])
        familias.add(fam)
        categorias.add(o.get("categoria"))
        shark = shark or marcas.eh_marca(o)
        vagas_ae -= o.get("plataforma") == "aliexpress"
        vagas_ml -= o.get("plataforma") == "mercadolivre"
        print(f"🛍️  {len(itens)}. {o['titulo'][:60]} — {_preco_txt(o)} ({o.get('categoria')})")

    # 🗂️ dia temático (src/linhas.py): primeiro só a linha do dia; se não fechar, completa com as outras
    grupos = [lista]
    tematicos = 0   # quantos grupos do começo são de um tema só (neles não se exige categoria diferente)
    if linhas.ligado():
        lista = linhas.ordenar(lista)
        grupos = [[o for o in lista if linhas.eh_do_dia(o)], [o for o in lista if not linhas.eh_do_dia(o)]]
        print(f"🗂️  Linha do dia: {', '.join(linhas.do_dia())} ({len(grupos[0])} na fila)")
        tematicos = 1 if (TEMATICO if tematico is None else tematico) and linhas.do_dia() != [linhas.MAIS_VENDIDOS] else 0
    elif (TEMATICO if tematico is None else tematico) and not so_especiais:
        # 01/01/2027 (ideia do Muse): carrossel de um tema só (cozinha, casa, pet...). Vai a linha com candidatos
        # suficientes que está há mais tempo sem sair (não repete tema em dias seguidos); se nenhuma fecha, mistura.
        tema = tema_da_vez(lista, loja)
        if tema:
            grupos = [[o for o in lista if linhas.de(o) == tema], [o for o in lista if linhas.de(o) != tema]]
            tematicos = 1
            print(f"🗂️  Tema do carrossel: {tema} ({len(grupos[0])} candidatos)")
    if not loja and agora().strftime("%Y-%m-%d") <= config.ML_LANCAMENTO_ATE:
        # 🆕 lançamento do Mercado Livre: 1 achado do ML na frente do carrossel (máx 2 por dia, como sempre)
        for o in lista:
            if itens or vagas_ml <= 0:
                break
            if o.get("plataforma") == "mercadolivre":
                tentar(o, False)
    for g, grupo in enumerate(grupos):
        if g < tematicos:   # grupo de um tema só: fecha o carrossel com ele inteiro ou não usa
            if itens and g > 0:
                continue
            antes = list(itens)
            for o in grupo:
                if len(itens) >= QTD:
                    break
                tentar(o, False)
            if len(itens) >= MINIMO:   # fechou o tema: carrossel só com ele (mesmo que com menos de QTD)
                break
            if len(itens) < MINIMO:   # não fechou o tema: devolve e tenta o próximo grupo
                for it in itens[len(antes):]:
                    ids.discard(it["oferta"]["id"])
                itens[:] = antes
                familias, categorias = {variedade.familia(it["oferta"]) for it in itens}, {it["oferta"].get("categoria") for it in itens}
            continue
        for so_categoria_nova in (True, False):
            for o in grupo:
                if len(itens) >= QTD:
                    break
                tentar(o, so_categoria_nova)
    if camadas.ligado():   # ⭐ especiais na frente (a capa é sempre um achado do Zé)
        itens.sort(key=lambda it: not camadas.especial(it["oferta"]))
        especiais = sum(camadas.especial(it["oferta"]) for it in itens)
        if especiais < camadas.ESPECIAIS_POR_CARROSSEL_MIN and not loja:
            if tematicos and not linhas.ligado():   # o tema não tinha especial que passasse: tenta misturado
                print("↩️  Tema sem achado especial: tentando o carrossel misturado.")
                return escolher(fila, conferir, so_especiais, tematico=False)
            print(f"⚠️  Só {especiais} achado(s) especial(is) na fila: sem especial não tem carrossel.")
            return []
        print(f"⭐ {especiais} especiais + 🏷️ {len(itens) - especiais} conhecidos")
    for it in itens:
        linhas.marcar(it["oferta"])
    return itens


# ---------------------------------------------------------------- slides dos produtos
def slide_produto(oferta, foto, pos, destino, v=0, tiktok=False):
    """Arte do produto no estilo `v` (0 = a do feed da conta; 1 e 2 = versões diferentes), com o número para "QUERO 2".
    tiktok=True (só Garimpo): a faixa manda digitar o número do achado no link do perfil."""
    if ANA:
        artes.produto_ana(v % artes.N_PRODUTO, oferta, foto, pos, destino)
    else:
        artes.produto_garimpo(v % artes.N_PRODUTO, oferta, foto, pos, destino, tiktok=tiktok)


def slides_tiktok(itens, pasta, prefixo, v, capa_img=None):
    """Versão TikTok (Modo Foto) do carrossel: capa, todos os produtos com "digite #142 no link do perfil" e o
    slide final sem QUERO. Devolve os nomes dos arquivos em `pasta` (vazio se o kit do TikTok está desligado)."""
    if not tiktok_kit.ligado():
        return []
    try:
        if not capa_img:   # de manhã o Instagram abre com o vídeo do Zé; no TikTok a capa é sempre a de produto
            capa_img = f"{prefixo}-tiktok-capa.jpg"
            artes.capa_produto(itens[0]["oferta"], itens[0]["foto"], len(itens) - 1, "joia", pasta / capa_img)
        arqs = [capa_img]
        for i, it in enumerate(itens, 1):
            nome = f"{prefixo}-tiktok-{i}.jpg"
            slide_produto(it["oferta"], it["foto"], i, pasta / nome, v, tiktok=True)
            arqs.append(nome)
        nome = f"{prefixo}-tiktok-fim.jpg"
        artes.final_garimpo(v, len(itens), v, tiktok=True).save(pasta / nome, quality=92)
        arqs.append(nome)
        return arqs
    except Exception as e:
        print(f"::warning::Slides do TikTok não saíram ({e}); o carrossel sai mesmo assim.")
        return []


# ---------------------------------------------------------------- slide final
def slide_final(n, v, frase=None):
    return artes.final_ana(v, n) if ANA else artes.final_garimpo(v, n, v, frase=frase)


# ---------------------------------------------------------------- vídeo de abertura
def _carregar_estado():
    if ARQ_ESTADO.exists():
        return json.loads(ARQ_ESTADO.read_text(encoding="utf-8"))
    return {"videos": {}, "n": 0}


def variante():
    """Número do carrossel (cada um usa uma versão diferente das artes). ACHADOS_VARIANTE força uma, p/ prévias."""
    forcada = os.getenv("ACHADOS_VARIANTE")
    if forcada not in (None, ""):
        return int(forcada)
    return int(_carregar_estado().get("n", 0))

def escolher_video():
    """Vídeo do Zé (ou da Ana) da vez: primeiro os que nunca abriram um carrossel, depois o mais antigo."""
    from . import ze
    lista = [v for v in ze.videos() if "busca" not in v.name and not ze.e_tatu(v.name)]   # Tatu não abre oferta
    # vídeo novo estreia como Reels próprio (ze.py); só depois pode abrir carrossel
    ja_estrearam = {p["video"] for p in ze._carregar().get("posts", [])}
    lista = [v for v in lista if v.name in ja_estrearam] or lista
    if not lista:
        raise RuntimeError(f"sem vídeos {ze.PREFIXO}*.mp4 em {ze.PASTA}")
    usados = _carregar_estado()["videos"]
    novos = [v for v in lista if v.name not in usados]
    if novos:
        return random.choice(novos)
    return min(lista, key=lambda v: usados[v.name])


def gerar_video_abertura(destino, v=0):
    """O vídeo deles em 4:5, com o título por cima e música baixinha (some quando falam). Devolve o nome do clipe."""
    from . import ze
    clipe = escolher_video()
    faixa = str(destino)[: -len(".mp4")] + "-faixa.png"
    bruto = str(destino)[: -len(".mp4")] + "-bruto.mp4"
    from .ze import dias_para_black_friday
    artes.faixa_titulo(faixa, v, dias_para_black_friday())
    dur = max(4.0, ze._duracao(clipe))
    filtro = (f"[0:v]scale={L}:{A}:force_original_aspect_ratio=increase,crop={L}:{A}:(iw-{L})/2:(ih-{A})*0.25,"
              f"setsar=1,fps=30,tpad=stop_mode=clone:stop_duration={dur:.2f}[b];[b][1:v]overlay=0:0,format=yuv420p[v];"
              "[0:a]aresample=44100,aformat=channel_layouts=stereo,apad[a]")
    subprocess.run([ze._ffmpeg(), "-y", "-loglevel", "error", "-i", str(clipe), "-i", faixa,
                    "-filter_complex", filtro, "-map", "[v]", "-map", "[a]", "-t", f"{dur:.2f}",
                    "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-profile:v", "high",
                    "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", bruto], check=True)
    os.remove(faixa)
    try:
        musicas = ze.escolher_musicas({"id": clipe.name}, dur) if ze.MUSICA_LIGADA else []
        if musicas:
            ze._com_musica(bruto, musicas, str(destino))
            os.remove(bruto)
    except Exception as e:
        print(f"::warning::Música do vídeo de abertura não entrou ({e}).")
    if os.path.exists(bruto):
        os.replace(bruto, destino)
    print(f"{'💚 Ana' if ANA else '🤠 Zé'} abre o carrossel: {clipe.name}")
    return clipe.name


def gerar_story(clipe, destino):
    """Story 9:16 com o mesmo vídeo deles e o aviso "carrossel novo no perfil" (story é onde a Ana mais aparece)."""
    from . import ze
    png = str(destino)[: -len(".mp4")] + ".png"
    cam = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    d = ImageDraw.Draw(cam)
    if ANA:
        from . import layout_ana as la
        f1, f2 = la.serif(80), la.sans(44, "SemiBold")
        d.rounded_rectangle((60, 1500, 1020, 1800), 50, fill=(255, 248, 244, 230))
        cor1, cor2 = la.TEXTO, la.ROSA_ESCURA
        t1, t2 = "achadinhos novos!", "corre no perfil e confere"
    else:
        f1, f2 = imagem._fonte(76, "Black"), imagem._fonte(44, "SemiBold")
        d.rounded_rectangle((60, 1500, 1020, 1800), 50, fill=(45, 28, 12, 225))
        cor1, cor2 = imagem.DOURADO_CLARO, imagem.BRANCO
        t1, t2 = "ACHADOS NOVOS!", "corre no perfil e confere"
    d.text(((1080 - d.textlength(t1, font=f1)) / 2, 1560), t1, font=f1, fill=cor1)
    d.text(((1080 - d.textlength(t2, font=f2)) / 2, 1690), t2, font=f2, fill=cor2)
    cam.save(png)
    filtro = ("[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,fps=30[v];"
              "[v][1:v]overlay=0:0,format=yuv420p[o]")
    subprocess.run([ze._ffmpeg(), "-y", "-loglevel", "error", "-i", str(ze.PASTA / clipe), "-i", png,
                    "-filter_complex", filtro, "-map", "[o]", "-map", "0:a?", "-c:v", "libx264", "-preset", "medium",
                    "-crf", "21", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(destino)], check=True)
    os.remove(png)


SEG_SLIDE = 2.6   # segundos de cada produto no Short


def gerar_short(pasta, arquivos, destino):
    """Short 9:16 do YouTube (só Garimpo VIP): o vídeo de abertura e depois cada slide do carrossel, sobre um
    fundo desfocado da própria imagem. O áudio do Zé fica no começo e uma música entra nos produtos."""
    from . import ze
    abertura, slides = pasta / arquivos[0], [pasta / a for a in arquivos[1:]]
    d0 = ze._duracao(abertura)
    resto = SEG_SLIDE * len(slides)
    ent = ["-i", str(abertura)]
    for sl in slides:
        ent += ["-loop", "1", "-t", f"{SEG_SLIDE}", "-framerate", "30", "-i", str(sl)]
    vert = ("split[f{i}][g{i}];[g{i}]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
            "boxblur=30:2,eq=brightness=-0.12[bg{i}];[f{i}]scale=1080:-2[fr{i}];"
            "[bg{i}][fr{i}]overlay=(W-w)/2:(H-h)/2,setsar=1,fps=30,format=yuv420p[v{i}];")
    filtro = "".join(f"[{i}:v]" + vert.format(i=i) for i in range(len(slides) + 1))
    filtro += "".join(f"[v{i}]" for i in range(len(slides) + 1)) + f"concat=n={len(slides) + 1}:v=1:a=0[v];"
    filtro += f"[0:a]aresample=44100,aformat=channel_layouts=stereo,atrim=0:{d0:.2f},apad=whole_dur={d0:.2f}[a0];"
    musicas = ze.escolher_musicas({"id": f"short-{destino.name}"}, resto) if ze.MUSICA_LIGADA else []
    if musicas:
        ent += ["-i", str(musicas[0])]
        filtro += (f"[{len(slides) + 1}:a]aresample=44100,aformat=channel_layouts=stereo,atrim=0:{resto:.2f},"
                   f"apad=whole_dur={resto:.2f},volume={ze.VOLUME_MUSICA},afade=t=in:d=0.5,"
                   f"afade=t=out:st={max(0, resto - 1):.2f}:d=1[a1];")
    else:
        filtro += f"anullsrc=r=44100:cl=stereo,atrim=0:{resto:.2f}[a1];"
    filtro += "[a0][a1]concat=n=2:v=0:a=1[a]"
    subprocess.run([ze._ffmpeg(), "-y", "-loglevel", "error", *ent, "-filter_complex", filtro,
                    "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "medium", "-crf", "21",
                    "-profile:v", "high", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(destino)],
                   check=True)


def titulo_short(itens):
    maior = max(float(str(it.get("preco_fmt", "0")).replace(".", "").replace(",", ".") or 0) for it in itens)
    if not maior:   # 09/12/2026: carrossel só do Mercado Livre, sem preço na API
        return f"{len(itens)} mais vendidos do Mercado Livre que o Zé garimpou 🤠⛏️ #shorts"
    return f"{len(itens)} achados do Zé até R$ {maior:.0f} 🤠⛏️ #shorts".replace(".", ",")


def descricao_short(itens, legenda_ig):
    lista = "\n".join(f"{NUM[i]} {_curto(it.get('titulo') or it['nome'])} — {_preco_txt(it)}"
                      + (f" (achado #{it['num']})" if it.get("num") else "")
                      for i, it in enumerate(itens))
    tags = " ".join(t for t in legenda_ig.split() if t.startswith("#"))
    return (f"O Zé garimpou {len(itens)} achados com nota alta e muita venda:\n\n{lista}\n\n"
            f"👇 Comenta QUERO + o número aqui que o Zé te responde. Ou comenta no carrossel do Instagram "
            f"{config.ARROBA} que o Zé manda o link no direct. Ofertas o dia todo no Telegram: t.me/garimpovipofertas\n"
            f"Todos os achados de hoje: https://{config.PAGINA_BIO} (digite o número do achado e abre direto na loja)\n\n"
            "Preços conferidos na hora do post, podem mudar na loja. Links de afiliado: você paga o mesmo.\n\n"
            f"{tags} #shorts #achadinhos")


# ---------------------------------------------------------------- legenda
def legenda(itens):
    from . import linhas as _linhas
    from .ze import HASHTAGS, HASHTAGS_ANA, dias_para_black_friday
    n = len(itens)
    if ANA:
        linhas = [f"💚 {n} achadinhos que eu separei pra você hoje!", ""]
    else:
        # 31/10/2026: a 1ª linha leva as palavras de busca (Instagram também busca por palavra-chave)
        # 01/01/2027 (ideia do Muse): a 1ª linha fala do benefício/tema ("4 achados de cozinha por menos de R$ 60")
        linhas = [titulo_beneficio([it["oferta"] for it in itens]) + " 🤠⛏️",
                  f"O Zé garimpou {n} achados pra você hoje!", ""]
        tema = _linhas.abertura_legenda()   # 🗂️ dia temático: "🍳 Quinta é Dia da Cozinha no Garimpo!"
        # só anuncia o dia temático se os produtos forem mesmo da linha do dia (nada de "Dia da Beleza" com azulejo)
        if tema and all(_linhas.eh_do_dia(it["oferta"]) for it in itens):
            linhas.insert(1, tema)
    for i, it in enumerate(itens):
        o = it["oferta"]
        linhas.append(f"{NUM[i]} {_curto(o['titulo'])} — {_preco_txt(o)}")
    if ANA:
        linhas += ["", "👇 Comenta QUERO + o número (ex.: QUERO 2) que eu te mando o link no direct! 💚",
                   "💬 Quer outra coisa? Comenta o que você procura que eu busco pra você."]
    else:
        # 01/01/2027: um CTA só (QUERO + número); Busca do Zé e link da bio ficam na bio
        linhas += ["", "👇 Comenta QUERO + o número (ex.: QUERO 2) que o Zé te manda o link no direct!"]
    dias = dias_para_black_friday()
    if 0 < dias <= 45:
        linhas.append(f"⏳ Faltam {dias} dias pra Black Friday! " + ("Me segue pra ver tudo primeiro 💚" if ANA
                                                                    else "Segue o Zé pra ver tudo primeiro!"))
    if ANA and config.LEMBRETE_BIO:
        linhas.append(config.LEMBRETE_BIO)
    linhas += ["", "Preços conferidos na hora do post — podem mudar na loja. Links de afiliado: você paga o mesmo.",
               "", HASHTAGS_ANA if ANA else HASHTAGS]
    return "\n".join(linhas)


def _curto(nome, n=60):
    """Nome curto sem cortar no meio: corta na palavra e tira o que fica pendurado ("de", "com", "para", "-")."""
    nome = " ".join(str(nome).split())
    if len(nome) <= n:
        return nome
    partes = nome[:n + 1].rsplit(" ", 1)[0].split(" ")
    while partes and (partes[-1].lower() in PENDURADAS or not any(c.isalnum() for c in partes[-1])):
        partes.pop()
    return " ".join(partes).rstrip(",;:-–") or nome[:n]


PENDURADAS = {"de", "da", "do", "das", "dos", "com", "para", "pra", "e", "em", "no", "na", "a", "o", "ou", "sem",
              "por", "até", "p/", "c/", "kit"}
NOME_LINHA = {"casa": "casa", "cozinha": "cozinha", "beleza": "beleza", "tech": "tecnologia", "ferramentas": "ferramentas",
              "carro": "carro", "pet": "pet", "bebe": "criança"}


def tema_da_vez(lista, loja=""):
    """Linha (tema) do carrossel de hoje: das que têm pelo menos MINIMO candidatos (especiais contam primeiro),
    a que saiu há mais tempo (data em achados.json "temas"); empate → a com mais candidatos. None = misturar."""
    from . import camadas, linhas as _linhas
    por = {}
    for o in lista:
        lin = _linhas.de(o)
        if lin != "achados":
            por.setdefault(lin, []).append(o)
    def fecha(lin):
        v = por[lin]
        if camadas.ligado() and not loja:   # precisa de especial para abrir (regra das camadas)
            return len(v) >= MINIMO and any(camadas.especial(o) for o in v)
        return len(v) >= MINIMO
    ok = [lin for lin in por if fecha(lin)]
    if not ok:
        return None
    usados = _carregar_estado().get("temas") or {}
    return min(ok, key=lambda lin: (usados.get(lin, ""), -len(por[lin])))


def titulo_beneficio(ofertas):
    """1ª linha do carrossel (01/01/2027): tema + teto de preço arredondado ("3 achados de cozinha por menos de R$ 60").
    Produtos de linhas diferentes: "3 achados do Zé por menos de R$ 60: nome, nome e mais"."""
    from . import linhas as _linhas
    precos = [tiktok_kit._preco(o) for o in ofertas]
    n = len(ofertas)
    if not precos or not max(precos):
        return tiktok_kit.linha_busca(ofertas)
    teto = max(precos)
    passo = 10 if teto < 100 else 50 if teto < 500 else 100
    teto_txt = f"{(int(teto // passo) + 1) * passo:,}".replace(",", ".")
    lins = {_linhas.de(o) for o in ofertas}
    if len(lins) == 1 and next(iter(lins)) in NOME_LINHA:
        return f"{n} achados de {NOME_LINHA[next(iter(lins))]} por menos de R$ {teto_txt}"
    nomes = [_curto(o.get("titulo") or o.get("nome") or "", 30) for o in ofertas]
    return f"{n} achados do Zé por menos de R$ {teto_txt}: " + ", ".join(nomes[:2]) + (" e mais" if n > 2 else "")


# ---------------------------------------------------------------- preparar / publicar
def capa_de_produto():
    """Garimpo VIP (30/10/2026, ok do Fred): o carrossel da manhã abre com o vídeo do Zé e o da tarde com a capa de
    produto (Zé pequeno embaixo). ACHADOS_CAPA=produto ou ACHADOS_CAPA=ze força um dos dois."""
    if ANA:
        return False
    forcada = (os.getenv("ACHADOS_CAPA") or "").strip().lower()
    if forcada in ("produto", "ze"):
        return forcada == "produto"
    return agora().hour >= 15


def gerar(itens, pasta):
    v = variante()
    pasta.mkdir(parents=True, exist_ok=True)
    marca = int(time.time())
    arqs = []
    nome = f"achados-{marca}-1.mp4"
    clipe = gerar_video_abertura(pasta / nome, v)   # com capa de produto, o vídeo fica só para o Short
    capa = capa_de_produto()
    if capa:
        video, nome = nome, f"achados-{marca}-capa.jpg"
        artes.capa_produto(itens[0]["oferta"], itens[0]["foto"], len(itens) - 1, ("aponta", "joia")[v % 2],
                           pasta / nome)
        print("🖼️  Carrossel abre com a capa de produto (Zé pequeno embaixo).")
    arqs.append(nome)
    for i, it in enumerate(itens, 2):
        if capa and i == 2:   # o produto 1 já está na capa
            continue
        nome = f"achados-{marca}-{i}.jpg"
        slide_produto(it["oferta"], it["foto"], i - 1, pasta / nome, v)
        arqs.append(nome)
    nome = f"achados-{marca}-{len(itens) + 2}.jpg"
    frase = artes.frase_compartilhar([it["oferta"] for it in itens], v)
    slide_final(len(itens), v, frase).save(pasta / nome, quality=92)
    arqs.append(nome)
    short = None
    if not ANA and os.getenv("ACHADOS_SHORT", "1") != "0":
        try:
            short = f"achados-{marca}-short.mp4"
            fim_yt = f"achados-{marca}-final-yt.jpg"   # no YouTube não tem direct: o slide final muda
            artes.final_garimpo(v, len(itens), v, youtube=True, frase=frase).save(pasta / fim_yt, quality=92)
            gerar_short(pasta, ([video] if capa else []) + arqs[:-1] + [fim_yt], pasta / short)
        except Exception as e:
            print(f"::warning::Short do YouTube não saiu ({e}); o carrossel sai mesmo assim.")
            short = None
    story = None
    try:
        story = f"achados-{marca}-story.mp4"
        gerar_story(clipe, pasta / story)
    except Exception as e:
        print(f"::warning::Story do carrossel não saiu ({e}); o carrossel sai mesmo assim.")
        story = None
    tiktok = slides_tiktok(itens, pasta, f"achados-{marca}", v, arqs[0] if capa else None)
    return {"arquivos": arqs, "clipe": clipe, "story": story, "short": short, "tiktok": tiktok,
            "legenda_tiktok": tiktok_kit.legenda([it["oferta"] for it in itens]) if tiktok else "",
            "itens": [{k: it["oferta"].get(k) for k in ("id", "nome", "titulo", "preco_fmt", "link_afiliado", "plataforma", "imagem", "num", "sem_preco", "linha")}
                      for it in itens]}


def preparar():
    _saida("tem_post", "false")
    if not instagram.tem_token():
        print("⏸️  Token do Instagram ausente — carrossel em espera.")
        return
    fila = carregar_fila()
    itens = escolher(fila)
    from . import jogos   # 🎲 segunda "Esse ou esse?", quinta "Adivinha o preço" (src/jogos.py)
    jogo = jogos.modo_de_hoje() if capa_de_produto() else None
    if jogo and any(it["oferta"].get("sem_preco") for it in itens):   # 09/12/2026: brincadeira precisa de preço
        print("🎲 Brincadeira pulada hoje: tem produto do Mercado Livre sem preço.")
        jogo = None
    if jogo == "duelo":   # 01/01/2027: "Esse ou esse?" só com produtos do mesmo tipo e faixa de preço
        par = jogos.par_comparavel(itens)
        if par:
            itens = par
        else:
            print("🎲 \"Esse ou esse?\" pulado hoje: nenhum par do mesmo tipo e faixa de preço; sai o carrossel normal.")
            jogo = None
    if jogo:
        itens = itens[:jogos.QTD[jogo]]
    if len(itens) >= (jogos.QTD[jogo] if jogo else MINIMO):
        for it in itens:   # número fixo do achado (#142), para o TikTok/YouTube e a busca da página da bio
            numeros.numerar(it["oferta"])
    salvar_fila(fila)   # guarda o que foi descartado na conferência de preço
    if len(itens) < (jogos.QTD[jogo] if jogo else MINIMO):
        print(f"⚠️  Só {len(itens)} produtos bons na fila — não vale postar carrossel tão curto.")
        return
    pasta = PASTA_SITE / "midia" / "achados"
    (PASTA_SITE).mkdir(parents=True, exist_ok=True)
    (PASTA_SITE / ".nojekyll").write_text("")
    for fixo in (config.RAIZ / "assets" / "paginas").glob("*.[ht][tx][mt]*"):
        (PASTA_SITE / fixo.name).write_text(fixo.read_text(encoding="utf-8"), encoding="utf-8")
    if jogo:
        info = jogos.gerar(jogo, itens, pasta, variante())
        info["legenda"] = jogos.legenda(jogo, itens, info)
        print(f"🎲 Hoje o carrossel é brincadeira: {jogo}.")
    else:
        info = gerar(itens, pasta)
        info["legenda"] = legenda(itens)
    ARQ_PROXIMO.write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
    _saida("tem_post", "true")
    print(f"🛍️  Carrossel de achados preparado com {len(itens)} produtos.")


def publicar():
    from .postar import _esperar_url
    info = json.loads(ARQ_PROXIMO.read_text(encoding="utf-8"))
    base = (os.getenv("PAGES_URL") or "").rstrip("/")
    if not base:
        raise RuntimeError("PAGES_URL ausente.")
    urls = [f"{base}/midia/achados/{a}" for a in info["arquivos"]]
    for u in urls:
        _esperar_url(u)
    ig_id = instagram.conferir_conta()["user_id"]
    filhos = [instagram.criar_item_carrossel(ig_id, video_url=u) if u.endswith(".mp4")
              else instagram.criar_item_carrossel(ig_id, imagem_url=u) for u in urls]
    for c in filhos:
        instagram.aguardar_container(c)
    cont = instagram.criar_carrossel(ig_id, filhos, info["legenda"])
    instagram.aguardar_container(cont)
    media_id = instagram.publicar(ig_id, cont)
    permalink = instagram.permalink(media_id)
    agora_s = agora().strftime(FMT)
    # registro que o responder lê ("QUERO 2" → link do 2º; só "QUERO" → lista com todos)
    dados = json.loads(ARQ_TOP.read_text(encoding="utf-8")) if ARQ_TOP.exists() else {"posts": {}}
    dados["posts"][media_id] = {"tipo": "achados", "rotulo": agora().strftime("%d/%m"), "itens": info["itens"],
                                **({"jogo": info["jogo"]} if info.get("jogo") else {}),
                                "postado_em": agora_s, "permalink": permalink}
    limite = (agora() - timedelta(days=60)).strftime(FMT)
    dados["posts"] = {k: v for k, v in dados["posts"].items() if v.get("postado_em", "") >= limite}
    ARQ_TOP.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")
    # as ofertas saem da fila de pendentes (sem id_post: quem responde por elas é o registro acima)
    fila = carregar_fila()
    for it in info["itens"]:
        o = fila["ofertas"].get(it["id"])
        if o:
            o.update({"status": "postado", "formato": "achados", "postado_em": agora_s,
                      "postado_ts": time.time(), "achados_post": media_id, "permalink": permalink})
    salvar_fila(fila)
    vitrine.gerar()
    if not ANA:
        extras = espelhar(info, [u for u in urls if not u.endswith(".mp4")], base)
        if extras:
            dados["posts"][media_id].update(extras)
            ARQ_TOP.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")
    estado = _carregar_estado()
    if info.get("clipe"):   # brincadeira (src/jogos.py) não tem vídeo de abertura
        estado["videos"][info["clipe"]] = agora_s
    estado["n"] = int(estado.get("n", 0)) + 1
    lins = {it.get("linha") for it in info.get("itens") or []}
    if len(lins) == 1 and None not in lins:   # 01/01/2027: guarda o tema para não repetir em seguida
        estado.setdefault("temas", {})[lins.pop()] = agora_s
    ARQ_ESTADO.write_text(json.dumps(estado, ensure_ascii=False, indent=2), encoding="utf-8")
    ARQ_PROXIMO.unlink(missing_ok=True)
    print(f"✅ Carrossel de achados publicado ({config.ARROBA}): {permalink or media_id}")
    if info.get("tiktok"):
        tiktok_kit.enviar([PASTA_SITE / "midia" / "achados" / a for a in info["tiktok"]], info["legenda_tiktok"])
    if info.get("story"):
        try:
            surl = f"{base}/midia/achados/{info['story']}"
            _esperar_url(surl)
            cs = instagram.criar_story(ig_id, video_url=surl)
            instagram.aguardar_container(cs)
            instagram.publicar(ig_id, cs)
            print("📲 Story avisando do carrossel publicado.")
        except Exception as e:
            print(f"::warning::Story do carrossel falhou: {e}")


def espelhar(info, urls_fotos, base):
    """Garimpo VIP: o mesmo carrossel vai para a Página do Facebook (post com as fotos) e para o YouTube Shorts.
    Falha aqui não derruba o post do Instagram, que já saiu."""
    from . import facebook, youtube
    from .postar import legenda_facebook
    extras = {}
    if facebook.configurado() and os.getenv("ACHADOS_FACEBOOK", "1") != "0":
        try:
            extras["fb_post"] = facebook.postar_album(urls_fotos, legenda_facebook(info["legenda"]))
            print(f"📘 Carrossel na página do Facebook: {facebook.permalink(extras['fb_post']) or extras['fb_post']}")
        except Exception as e:
            print(f"::warning::Facebook falhou: {e}")
    else:
        print("⏸️  Facebook não configurado (FB_PAGE_ID / FB_PAGE_TOKEN) — carrossel só no Instagram.")
    arq = PASTA_SITE / "midia" / "achados" / (info.get("short") or "")
    if info.get("short") and arq.exists() and youtube.configurado():
        try:
            extras["yt_video"] = youtube.enviar_video(arq, titulo_short(info["itens"]),
                                                      descricao_short(info["itens"], info["legenda"]),
                                                      ["achadinhos", "shopee", "achados", "ofertas", "zé garimpo"])
            print(f"▶️  Carrossel no YouTube Shorts: https://youtube.com/shorts/{extras['yt_video']}")
        except Exception as e:
            print(f"::warning::YouTube falhou: {e}")
    elif not youtube.configurado():
        print("⏸️  YouTube não configurado (YT_CLIENT_ID / YT_CLIENT_SECRET / YT_REFRESH_TOKEN).")
    return extras


def previa():
    fila = carregar_fila()
    itens = escolher(fila, conferir=False)
    if len(itens) < MINIMO:
        print(f"⚠️  Só {len(itens)} produtos na fila.")
        return
    pasta = config.RAIZ / "data" / "relatorios" / "achados"
    shutil.rmtree(pasta, ignore_errors=True)
    info = gerar(itens, pasta)
    (pasta / "legenda.txt").write_text(legenda(itens), encoding="utf-8")
    print(legenda(itens))
    print("Arquivos:", ", ".join(info["arquivos"]))


if __name__ == "__main__":
    acao = {"preparar": preparar, "publicar": publicar, "previa": previa}.get(sys.argv[1] if len(sys.argv) > 1 else "")
    if not acao:
        print("Uso: python -m src.achados preparar|publicar|previa")
        sys.exit(2)
    try:
        acao()
    except Exception as e:
        print(f"::error::{e}")
        sys.exit(1)
