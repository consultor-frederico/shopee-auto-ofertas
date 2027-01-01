"""Zé Garimpo, o mascote do Garimpo VIP.

1) Começo ou final dos Reels, em rodízio de 3: dois Reels de oferta terminam com uma vinheta
   curtinha do Zé (assets/ze/finais/*.mp4) e o terceiro abre com 1,8 s dele (assets/ze/inicios/*.mp4,
   sem fala, para prender quem está rolando o feed). Nunca os dois no mesmo Reels.
   O robô alterna os clipes, sem repetir o do post anterior.
   O Reels inteiro ganha trilha de assets/musicas/: várias faixas diferentes emendadas com
   transição suave (sem abrir com a mesma do Reels anterior), mais baixas quando o Zé fala.
2) Post do Zé todo dia (ZE_DIAS; desde 27/10/2026, antes seg/qua/sex/dom): um filminho de assets/ze/ze_*.mp4 vira Reels (Instagram,
   story, página do Facebook e YouTube Shorts). Vídeo novo que ainda não saiu vai primeiro;
   depois o robô repete o que está há mais tempo sem sair. O post é apagado depois de 15 dias
   (src/limpeza.py), junto com as ofertas.

  python -m src.ze preparar   → se hoje é dia do Zé, copia o vídeo da vez para site/
  python -m src.ze publicar   → publica e registra em data/ze.json
"""
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta

from . import config

ANA = config.PERFIL == "ana"   # na @ananovoachados quem aparece é a Ana (assets/ana/videos/)
PASTA = config.RAIZ / "assets" / ("ana/videos" if ANA else "ze")
PREFIXO = "ana_" if ANA else "ze_"
PASTA_FINAIS = PASTA / "finais"
PASTA_INICIOS = PASTA / "inicios"
ARQ = config.PASTA_PERFIL / "ze.json"              # cada conta com o seu rodízio
ARQ_PROX = config.PASTA_PERFIL / "proximo_ze.json"
PASTA_SITE = config.RAIZ / "site"
# dias da semana do post do Zé (0 = segunda ... 6 = domingo); padrão todo dia (desde 27/10/2026)
# Ana: 3 posts próprios por semana, terça, quinta e sábado (ANA_DIAS; 0 = segunda)
_DIAS = os.getenv("ANA_DIAS", "1,3,5") if ANA else os.getenv("ZE_DIAS", "0,1,2,3,4,5,6")   # Ana: terça, quinta e sábado
DIAS_SEMANA = {int(d) for d in _DIAS.split(",") if d.strip().isdigit()}
NOMES_DIAS = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]
FINAL_LIGADO = os.getenv("ZE_NO_FINAL", "1") != "0"
INICIO_LIGADO = os.getenv("ZE_NO_INICIO", "1") != "0"
SEMPRE_NO_INICIO = os.getenv("ZE_SEMPRE_NO_INICIO", "1") != "0"   # 0 volta ao rodízio (2 no final, 1 no começo)
PASTA_MUSICAS = config.RAIZ / "assets" / ("ana/musicas" if ANA else "musicas")   # pasta vazia = sem música
# Trilhas do Tatu Carão: só nos vídeos ze_tatu_* (nunca nos Reels de oferta, que usam PASTA_MUSICAS)
PASTA_MUSICAS_TATU = config.RAIZ / "assets" / "musicas_tatu"


def e_tatu(nome):
    """Vídeo do Tatu Carão (sozinho ou com o Zé): ze_tatu_*.mp4."""
    return "ze_tatu_" in str(nome or "")
MUSICA_LIGADA = os.getenv("MUSICA_REELS", "1") != "0"
# Ana: música ambiente, bem de fundo
VOLUME_MUSICA = float(os.getenv("VOLUME_MUSICA", "0.35" if ANA else "0.6"))

PEDIDO = config.chamada_busca() + " (ex.: \"fone bluetooth\", \"air fryer\") 👇"   # chamada única (05/11/2026)
# 01/01/2027 (Fred, ideia do Muse): Reels do Zé com UM produto só na LEGENDA (o vídeo continua só o humor do Zé,
# porque produto dentro do vídeo derrubou o alcance para 3-7 em nov/2026). 1ª linha = produto + preço; um CTA só
# ("Comenta QUERO 1"). ZE_PRODUTO=0 volta para a legenda antiga sem produto.
PRODUTO_LIGADO = os.getenv("ZE_PRODUTO", "1") != "0" and not ANA
# frase do Zé entre o produto e o CTA; o rodízio pelo número do post nunca repete em dias seguidos
FRASES_PRODUTO = [
    "O Zé cavou o dia inteiro e esse foi o ouro que sobrou na peneira. ⛏️",
    "Passou pela peneira do Zé: nota alta, muita venda e preço conferido. 💎",
    "Enquanto o Zé apanhava da pá, achou isso aqui. Valeu o tombo. 😅",
    "De cada 100 que o Zé olha, quase todos vão pro descarte. Esse ficou. 🤠",
    "O Zé não faz milagre, mas olha nota, vendas e preço antes de mostrar. 🔎",
    "Achado de garimpeiro: útil, bem avaliado e sem preço de joalheria. ✨",
    "O Zé testou a paciência, não o produto: garimpou no meio de milhares. ⛏️",
    "Hoje a bateia do Zé brilhou com esse aqui. 💰",
    "O Zé jura que não é propaganda, é garimpo mesmo. 😂",
    "Tem dia que vem pedra, tem dia que vem ouro. Hoje veio isso. 🪙",
]
CTA_PRODUTO = "👇 Comenta QUERO 1 que o Zé te manda o link no direct!"
COMENTARIO_PRODUTO = "Quer o link? Comenta QUERO 1 que o Zé te manda no direct 👇🤠"
AVISO_PRODUTO = "Preço conferido na hora do post, pode mudar na loja. Link de afiliado: você paga o mesmo."
# hashtags (máx. 5): 3 fixas + 2 da linha do produto
TAGS_LINHA = {"casa": "#casaorganizada #utilidadesdomesticas", "cozinha": "#cozinhapratica #utensiliosdecozinha",
              "beleza": "#beleza #skincare", "tech": "#tecnologia #gadgets", "ferramentas": "#ferramentas #façavocêmesmo",
              "carro": "#carro #acessoriosautomotivos", "pet": "#pet #petshop", "bebe": "#brinquedos #presentecriativo"}

LEGENDAS = [
    "🤠 Você sabe quantos achados o Zé descartou hoje pra te mostrar só os que valem? "
    "Ele peneira a Shopee, o AliExpress e as lojas oficiais todo dia. Segue o Zé pra ver o que sobrou de ouro! ⛏️💎",
    "💰 Achadinho bom é achadinho garimpado! O Zé confere preço, nota e vendas antes de mostrar "
    "qualquer coisa. Segue a página pra não perder nenhum. ✨",
    "⛏️ Mais um dia de garimpo! O Zé cava, você escolhe. Segue o @garimpovip4 pra receber os achados "
    "antes de acabarem. 🛒",
    "🏆 Aqui só entra o que passou pela peneira do Zé: nota alta, vendas e preço bom. "
    "Segue pra ver o próximo achado! 💎",
    # 01/01/2027: mais modelos (rodízio pelo número do post, nunca o mesmo em dias seguidos)
    "😂 O Zé trabalha pesado pra você não cair em produto furado. Segue o @garimpovip4 e acompanha o garimpo! ⛏️",
    "🪙 Pedra a gente joga fora, ouro a gente mostra aqui. Segue o Zé! 🤠",
    "⛏️ Garimpeiro que é garimpeiro não desiste na primeira pá quebrada. Segue pra ver o próximo achado!",
    "🔎 Nota, vendas e preço: o Zé olha tudo antes de mostrar. Segue o @garimpovip4! 💎",
    "🤠 Se até o Zé sobrevive ao garimpo, você sobrevive à segunda-feira. Segue a página! ⛏️",
    "💰 Achado bom some rápido. Segue o Zé pra ver antes de acabar! 🛒",
]
# Contagem regressiva para a Black Friday (entra sozinha nos 45 dias antes)
LEGENDAS_BF = [
    "⏳ Faltam {dias} dias pra Black Friday! O Zé já está de olho nas ofertas e vai garimpar o que vale. "
    "Segue pra não perder! ⛏️",
    "🔥 Black Friday chegando: faltam {dias} dias. O Zé separa o ouro e deixa a furada de lado. "
    "Segue a página pra ver primeiro! 💎",
    "🤠 {dias} dias pra Black Friday e o Zé já está cavando! Segue e comenta o que você quer comprar "
    "que ele procura pra você. 🛒",
]
LEGENDAS_BF_HOJE = ["🔥 É HOJE! Black Friday! O Zé está garimpando as melhores ofertas. "
                    "Fica de olho nos posts e no direct! ⛏️💎"]
HASHTAGS = "#zegarimpo #garimpovip #achadinhos #achadinhosshopee #achadosdashopee"

# Tatu Carão, o arqui-inimigo do Zé (22/11/2026, pedido do Fred: "faça uma ficha dele na legenda")
ABERTURA_TATU = {
    "ze_tatu_chegada_semtrilha.mp4": "🚨 Tem alguém cavando no garimpo do Zé... e veio pra Black Friday.",
    "ze_tatu_prazer_semtrilha.mp4": "🎩 Ele chegou se apresentando. Prazer, Tatu Carão.",
    "ze_tatu_cronometro_semtrilha.mp4": "⏳ \"Acaba em 10 segundos!\"... há 3 semanas.",
    "ze_tatu_espelho_semtrilha.mp4": "🪞 Bastidores do arqui-inimigo do Zé: ensaiando o \"últimas unidades\".",
    "ze_tatu_leve-dois_semtrilha.mp4": "🧮 Leve 2, pague 3. A matemática do Tatu.",
    "ze_tatu_letrinha_semtrilha.mp4": "🔎 A promoção era imperdível. A letrinha miúda, nem tanto.",
    "ze_tatu_bonus_semtrilha.mp4": "🎁 O \"bônus exclusivo\" do Tatu: uma caixa vazia.",
}
FICHA_TATU = (
    "📋 FICHA DO TATU CARÃO\n"
    "• Quem é: o arqui-inimigo do Zé Garimpo\n"
    "• Especialidade: colar etiqueta bonita em pedra comum\n"
    "• Truques: preço inflado antes da Black, \"acaba em 10 segundos\", letrinha miúda e bônus de caixa vazia\n"
    "• Visual: terno roxo, gravata dourada e óculos escuros, até à noite\n"
    "• Ponto fraco: gente que olha nota e vendas antes de comprar"
)
PEDIDO_TATU = "🛡️ Não caia no Tatu! Comenta o que você quer comprar que o Zé garimpa e te manda no direct 👇"
HASHTAGS_TATU = "#tatucarao #zegarimpo #garimpovip #achadinhos #promocao"


def legenda_tatu(video):
    abertura = ABERTURA_TATU.get(video, "🦔 Olha quem voltou: o Tatu Carão, o arqui-inimigo do Zé.")
    return f"{abertura}\n\n{FICHA_TATU}\n\n{PEDIDO_TATU}\n\n{HASHTAGS_TATU}"

# Posts próprios da Ana (sem oferta): tom de amiga, sem prometer teste de produto
LEGENDAS_ANA = [
    "💚 Oi, gente! Aqui é a Ana. Todo dia eu caço achadinhos de beleza, moda, autocuidado e casa "
    "pra você não precisar ficar horas procurando. Me segue pra ver o que eu achei! ✨",
    "☕ Pausa pro cafezinho e já volto com mais achados! Me segue pra não perder nenhum. 💚",
    "🛍️ Achadinho bom é aquele que cabe no bolso e deixa o dia mais gostoso. Bora caçar achadinho juntas? "
    "Me segue e vem comigo! ✨",
    "✨ Me conta aqui nos comentários: que tipo de achadinho você quer ver mais por aqui? "
    "Eu leio tudo e caço pra você! 💬",
]
LEGENDAS_ANA_BF = [
    "⏳ Faltam {dias} dias pra Black Friday! Já estou de olho nos achadinhos de beleza, moda e casa. "
    "Me segue pra ver primeiro! 💚",
    "🔥 {dias} dias pra Black Friday! Me conta nos comentários o que você quer comprar que eu procuro pra você. ✨",
    "💚 Black Friday chegando, faltam {dias} dias. Eu separo os achados que valem e te mostro por aqui. "
    "Me segue pra não perder! 🛍️",
]
LEGENDAS_ANA_BF_HOJE = ["🔥 É HOJE! Black Friday! Estou caçando os melhores achadinhos pra você. "
                        "Fica de olho nos posts e no direct! 💚"]
PEDIDO_ANA = "💬 Comenta o que você mais gosta de ver: beleza, moda, autocuidado ou casa? Eu leio tudo! 💚"
HASHTAGS_ANA = "#ananovoachados #achadinhosfemininos #autocuidado #achadinhos #achadosdashopee"


def dias_para_black_friday(hoje=None):
    """Dias até a Black Friday (sexta depois da 4ª quinta de novembro). Negativo se já passou este ano."""
    hoje = (hoje or _agora()).date()
    nov1 = hoje.replace(month=11, day=1)
    quinta4 = nov1 + timedelta(days=(3 - nov1.weekday()) % 7 + 21)
    return ((quinta4 + timedelta(days=1)) - hoje).days


def _legenda_propria(n):
    """Legenda do post próprio: nos 45 dias antes da Black Friday entra a contagem regressiva."""
    dias = dias_para_black_friday()
    if 0 <= dias <= 45:
        if dias == 0:
            lista = LEGENDAS_ANA_BF_HOJE if ANA else LEGENDAS_BF_HOJE
        else:
            lista = LEGENDAS_ANA_BF if ANA else LEGENDAS_BF
        return lista[n % len(lista)].format(dias=dias)
    lista = LEGENDAS_ANA if ANA else LEGENDAS
    return lista[n % len(lista)]


def _ffmpeg():
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def _carregar():
    if ARQ.exists():
        return json.loads(ARQ.read_text(encoding="utf-8"))
    return {"posts": [], "ultimo_final": ""}


def _salvar(dados):
    ARQ.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")


def _agora():
    from .garimpar import agora
    return agora()


# ------------------------------------------------------------------ vinheta no fim dos Reels
def _escolher(pasta, chave, oferta=None):
    """Clipe da vez: alterna pela oferta e nunca repete o último usado."""
    clipes = sorted(pasta.glob("*.mp4"))
    if not clipes:
        return None
    dados = _carregar()
    ultimo = dados.get(chave, "")
    opcoes = [f for f in clipes if f.name != ultimo] or clipes
    semente = sum(map(ord, str((oferta or {}).get("id", time.time()))))
    escolhido = opcoes[semente % len(opcoes)]
    dados[chave] = escolhido.name
    _salvar(dados)
    return escolhido


def escolher_final(oferta=None):
    return _escolher(PASTA_FINAIS, "ultimo_final", oferta)


def escolher_inicio(oferta=None):
    return _escolher(PASTA_INICIOS, "ultimo_inicio", oferta)


def _duracao(arquivo):
    r = subprocess.run([_ffmpeg(), "-hide_banner", "-i", str(arquivo)], capture_output=True, text=True)
    import re
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", r.stderr)
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else 0.0


def _base_musica(nome):
    """'toys_are_us_2.mp3' → 'toys_are_us' (trechos da mesma música)."""
    import re
    return re.sub(r"(_\d+)?\.mp3$", "", nome or "")


def escolher_musicas(oferta=None, total=30.0):
    """Trilha da vez: uma sequência de músicas diferentes de assets/musicas/ para cobrir o Reels.
    Começa por uma faixa diferente da que abriu o Reels anterior e vai trocando de música
    a cada volta (só repete depois de usar todas)."""
    import random
    pasta = PASTA_MUSICAS_TATU if e_tatu((oferta or {}).get("id")) else PASTA_MUSICAS
    musicas = sorted(pasta.glob("*.mp3"))
    if not musicas:
        return []
    dados = _carregar()
    ultima = dados.get("ultima_musica", "")
    rnd = random.Random(str((oferta or {}).get("id", time.time())) + ultima)
    fila, lista, cobre = [], [], 0.0
    while cobre < total + 1:
        if not fila:
            fila = musicas[:]
            rnd.shuffle(fila)
            anterior = lista[-1].name if lista else ultima
            if len(fila) > 1 and fila[0].name == anterior:
                fila.append(fila.pop(0))
        # não emenda dois trechos da mesma música (toys_are_us_1 e toys_are_us_2)
        prev = _base_musica(lista[-1].name if lista else ultima)
        k = next((i for i, x in enumerate(fila) if _base_musica(x.name) != prev), 0)
        m = fila.pop(k)
        lista.append(m)
        cobre += max(1.0, _duracao(m) - 1.0)
    dados["ultima_musica"] = lista[0].name
    _salvar(dados)
    return lista


def _com_musica(video, musicas, saida):
    """Emenda as músicas uma na outra com transição suave até o fim do vídeo e
    abaixa o volume sempre que há voz no vídeo (o Zé falando, ou o áudio do vídeo manual)."""
    total = _duracao(video)
    entradas = ["-i", str(video)]
    for m in musicas:
        entradas += ["-i", str(m)]
    cadeia, ult = "", "[1:a]"
    for i in range(2, len(musicas) + 1):
        cadeia += (f"[{i}:a]aresample=44100,aformat=channel_layouts=stereo[s{i}];"
                   f"{ult}[s{i}]acrossfade=d=1:c1=tri:c2=tri[m{i}];")
        ult = f"[m{i}]"
    if len(musicas) > 1:
        cadeia = "[1:a]aresample=44100,aformat=channel_layouts=stereo[s1];" + cadeia.replace("[1:a]", "[s1]", 1)
    filtro = (f"{cadeia}{ult}aresample=44100,aformat=channel_layouts=stereo,atrim=0:{total:.2f},"
              f"volume={VOLUME_MUSICA},afade=t=out:st={max(0, total - 0.8):.2f}:d=0.8[m];"
              "[0:a]aresample=44100,aformat=channel_layouts=stereo,asplit[v][k];"
              "[m][k]sidechaincompress=threshold=0.03:ratio=6:attack=20:release=300[md];"
              "[v][md]amix=inputs=2:normalize=0:duration=first,alimiter=limit=0.95[a]")
    cmd = [_ffmpeg(), "-y", "-loglevel", "error", *entradas, "-filter_complex", filtro,
           "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
           "-movflags", "+faststart", str(saida)]
    subprocess.run(cmd, check=True)


def _vez_do_ze():
    """Rodízio de 3 Reels de oferta, para o Zé não aparecer demais:
    1º e 2º → Zé só no final; 3º → Zé só no começo. Depois recomeça.
    Devolve (quer_inicio, quer_final)."""
    if SEMPRE_NO_INICIO:   # 17/10/2026: todo Reels abre com um vídeo dele(a)
        return (True, False)
    dados = _carregar()
    n = int(dados.get("ciclo_reels", 0)) % 3
    dados["ciclo_reels"] = (n + 1) % 3
    _salvar(dados)
    return (n == 2, n != 2)


def emendar_final(reels, oferta=None):
    """Cola o Zé no começo ou a vinheta no fim do Reels (rodízio de _vez_do_ze) e põe música no Reels inteiro (mesmo arquivo).
    No Garimpo VIP é o Zé; na Ana Novo Achados é a Ana. Devolve o nome da vinheta usada."""
    quer_inicio, quer_final = _vez_do_ze()
    final = escolher_final(oferta) if (FINAL_LIGADO and quer_final) else None
    inicio = escolher_inicio(oferta) if (INICIO_LIGADO and quer_inicio) else None
    partes = ([inicio] if inicio else []) + [reels] + ([final] if final else [])
    if len(partes) > 1:
        saida = reels.with_suffix(".com-ze.mp4")
        entradas, filtro, junta = [], "", ""
        for i, arq in enumerate(partes):
            entradas += ["-i", str(arq)]
            filtro += (f"[{i}:v]scale=1080:1920:force_original_aspect_ratio=decrease,"
                       f"pad=1080:1920:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30,format=yuv420p[v{i}];"
                       f"[{i}:a]aresample=44100,aformat=channel_layouts=stereo[a{i}];")
            junta += f"[v{i}][a{i}]"
        filtro += f"{junta}concat=n={len(partes)}:v=1:a=1[v][a]"
        cmd = [_ffmpeg(), "-y", "-loglevel", "error", *entradas,
               "-filter_complex", filtro, "-map", "[v]", "-map", "[a]",
               "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-profile:v", "high",
               "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(saida)]
        subprocess.run(cmd, check=True)
        saida.replace(reels)
        if inicio:
            print(f"{'💚 Ana' if ANA else '🤠 Zé'} no começo do Reels: {inicio.name}")
            if oferta is not None:
                oferta["inicio_ze"] = inicio.name
        if final:
            print(f"{'💚 Ana' if ANA else '🤠 Zé'} no final do Reels: {final.name}")
    musicas = escolher_musicas(oferta, _duracao(reels)) if MUSICA_LIGADA else []
    if musicas:
        try:
            saida = reels.with_suffix(".com-musica.mp4")
            _com_musica(reels, musicas, saida)
            saida.replace(reels)
            nomes = " → ".join(m.stem for m in musicas)
            if oferta is not None:
                oferta["musica"] = nomes
            print(f"🎵 Músicas no Reels: {nomes}")
        except Exception as e:
            print(f"::warning::Música não entrou ({e}); o Reels sai sem ela.")
    return final.name if final else None


# ------------------------------------------------------------------ post do Zé (ZE_DIAS)
# Vídeos de temporada: só entram no rodízio (Reels do Zé e abertura de carrossel) nesses meses.
TEMPORADA = {
    "ze_amigo-secreto_semtrilha.mp4": (11, 12),
    "ze_treno_semtrilha.mp4": (11, 12),
    "ze_tatu_chegada_semtrilha.mp4": (11, 12),   # "Vim pra Black Friday!"
}


def videos(dados=None):
    mes = _agora().month
    lista = sorted(v for v in PASTA.glob(f"{PREFIXO}*.mp4") if mes in TEMPORADA.get(v.name, (mes,)))
    if dados is not None:   # 29/11/2026 (Fred): o Tatu Carão se despede. Cada vídeo dele sai só uma vez e nunca volta ao rodízio.
        ja = {p["video"] for p in dados.get("posts", [])}
        lista = [v for v in lista if not (e_tatu(v.name) and v.name in ja)]
    return lista


def video_da_vez(dados):
    """Zé: primeiro os que nunca saíram; depois o que está há mais tempo sem sair.
    Ana: sorteio entre os que nunca saíram; depois, entre a metade que está há mais tempo sem sair."""
    if ANA:
        import random
        uso = {}
        for p in dados["posts"]:
            uso[p["video"]] = max(uso.get(p["video"], ""), p["postado_em"])
        lista = videos()
        if not lista:
            return None
        novos = [v for v in lista if v.name not in uso]
        if novos:
            return random.choice(novos)
        antigos = sorted(lista, key=lambda v: uso[v.name])
        return random.choice(antigos[:max(1, len(antigos) // 2)])
    ultimo_uso = {}
    for p in dados["posts"]:
        ultimo_uso[p["video"]] = max(ultimo_uso.get(p["video"], ""), p["postado_em"])
    lista = videos(dados)
    if not lista:
        return None
    novos = [v for v in lista if v.name not in ultimo_uso]
    if novos:
        ordem = _ordem()   # assets/ze/ordem.txt: os que você quer na frente, um por linha
        return min(novos, key=lambda v: (ordem.index(v.name) if v.name in ordem else len(ordem), v.name))
    return min(lista, key=lambda v: ultimo_uso[v.name])


def _especial_de_hoje(hoje):
    """Anúncio aprovado pelo Fred com dia marcado: {"AAAA-MM-DD": {"video": "x.mp4", "legenda": "..."}}.
    O vídeo fica em assets/ze/especiais/ (fora do rodízio) e já vem pronto, com texto e música."""
    try:
        dados = json.loads((PASTA / "especiais.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    e = dados.get(hoje.strftime("%Y-%m-%d"))
    if e and (PASTA / "especiais" / e["video"]).exists():
        return e
    return None


def _ordem():
    arq = PASTA / "ordem.txt"
    try:
        return [l.strip() for l in arq.read_text(encoding="utf-8").splitlines() if l.strip() and not l.startswith("#")]
    except OSError:
        return []


def dias_desde_ultimo(dados):
    from .garimpar import BRT, FMT
    if not dados["posts"]:
        return None
    ult = max(p["postado_em"] for p in dados["posts"])
    return (_agora() - datetime.strptime(ult, FMT).replace(tzinfo=BRT)).days


def _saida(chave, valor):
    arq = os.getenv("GITHUB_OUTPUT")
    if arq:
        with open(arq, "a") as f:
            f.write(f"{chave}={valor}\n")


def produto_do_dia():
    """01/01/2027: 1 produto real da fila (especial, preço e foto conferidos agora) para a legenda do Reels do Zé.
    Não muda o vídeo. Devolve o item no formato do top.json (QUERO 1) ou None."""
    from . import achados, numeros
    from .garimpar import carregar_fila, salvar_fila
    fila = carregar_fila()
    itens = [it for it in achados.escolher(fila, so_especiais=True) if not it["oferta"].get("sem_preco")]
    salvar_fila(fila)   # guarda o que foi descartado na conferência de preço
    if not itens:
        return None
    itens.sort(key=lambda it: (it["oferta"].get("uau") or 0, it["oferta"].get("vendas") or 0), reverse=True)
    o = itens[0]["oferta"]
    numeros.numerar(o)
    salvar_fila(fila)
    print(f"🛍️  Produto do Reels: {o.get('titulo')} — R$ {o.get('preco_fmt')}")
    it = {k: o.get(k) for k in ("id", "nome", "titulo", "preco_fmt", "sem_preco", "link_afiliado", "plataforma",
                                "imagem", "num")}
    it["gancho"] = o.get("gancho") or ""
    it["linha"] = o.get("linha") or ""
    return it


def legenda_produto(it, n):
    """Legenda do Reels com produto: produto + preço na 1ª linha, frase do Zé, UM CTA, aviso curto e 5 hashtags."""
    from .achados import _curto
    linhas = [f"⛏️ Achado do dia: {_curto(it.get('titulo') or it.get('nome') or '', 70)} por R$ {it['preco_fmt']}"]
    gancho = " ".join(str(it.get("gancho") or "").split())
    if gancho:
        linhas.append(gancho[0].upper() + gancho[1:])
    linhas += ["", FRASES_PRODUTO[n % len(FRASES_PRODUTO)], "", CTA_PRODUTO, ""]
    if it.get("plataforma") == "aliexpress":
        linhas.append("🌎 Internacional (AliExpress): entrega mais demorada e pode ter imposto de importação.")
    linhas += [AVISO_PRODUTO, "", hashtags_produto(it)]
    return "\n".join(linhas)


def hashtags_produto(it):
    extra = TAGS_LINHA.get(it.get("linha") or "", "#achadinhosshopee #achadosdashopee")
    return "#zegarimpo #garimpovip #achadinhos " + extra


def preparar():
    from . import instagram
    _saida("tem_post", "false")
    if not instagram.tem_token():
        print("⏸️  Token do Instagram ausente.")
        return
    dados = _carregar()
    forcar = os.getenv("FORCAR") == "1"
    hoje = _agora()
    ja_hoje = any(p["postado_em"].startswith(hoje.strftime("%Y-%m-%d")) for p in dados["posts"])
    if not forcar and (hoje.weekday() not in DIAS_SEMANA or ja_hoje):
        dias = ", ".join(NOMES_DIAS[d] for d in sorted(DIAS_SEMANA))
        print(f"⏳ {'A Ana' if ANA else 'O Zé'} posta sozinho às {dias} (uma vez no dia). Hoje não.")
        return
    marco = None
    if not ANA:   # 🎉 passou de 150, 200, 250... seguidores: o post do dia vira a comemoração (src/marcos.py)
        from . import marcos
        if marcos.LIGADO:
            marco = marcos.marco_da_vez(marcos.seguidores())
    especial = None if (marco or ANA) else _especial_de_hoje(hoje)   # 📣 anúncio com data marcada (assets/ze/especiais.json)
    video = marcos.VIDEO if marco else (PASTA / "especiais" / especial["video"] if especial else video_da_vez(dados))
    if not video:
        print(f"⚠️  Nenhum vídeo {PREFIXO}*.mp4 em {PASTA}.")
        return
    pasta = PASTA_SITE / "midia"
    pasta.mkdir(parents=True, exist_ok=True)
    (PASTA_SITE / ".nojekyll").write_text("")
    for fixo in (config.RAIZ / "assets" / "paginas").glob("*.[ht][tx][mt]*"):
        (PASTA_SITE / fixo.name).write_text(fixo.read_text(encoding="utf-8"), encoding="utf-8")
    nome = f"{PREFIXO[:-1]}-{int(time.time())}.mp4"
    busca = ANA and "busca" in video.name   # chamada da Busca da Ana: faixa por cima + legenda #BuscaDaAna
    if marco:
        try:
            marcos.gravar_video(marco, pasta / nome)
        except Exception as e:
            print(f"::warning::Vídeo do marco de {marco} falhou ({e}); sai o post normal do Zé.")
            marco, video = None, video_da_vez(dados)
    itens = None   # 🛍️ Reels com produtos: Zé encolhe pro canto e 3 achados passam por cima (src/ze_vitrine.py)
    if especial:   # vídeo já pronto (texto na tela + música): sai como está, sem produtos
        shutil.copy(video, pasta / nome)
    elif not marco and not busca and not ANA:
        from . import ze_vitrine
        if ze_vitrine.LIGADO and not e_tatu(video.name):   # Tatu sai em tela cheia (é cena com fala, de 15-20 s)
            try:
                itens = ze_vitrine.preparar(video, pasta / nome)
            except Exception as e:
                print(f"::warning::Reels com produtos não saiu ({e}); sai o Reels só com o Zé.")
                itens = None
    produto = None   # 🛍️ 01/01/2027: 1 produto só na legenda (o vídeo não muda)
    if PRODUTO_LIGADO and not (marco or itens or especial or busca or e_tatu(video.name)):
        try:
            produto = produto_do_dia()
        except Exception as e:
            print(f"::warning::Produto da legenda não saiu ({e}); sai a legenda só com o Zé.")
    if marco or itens or especial:
        pass
    elif busca:
        from . import busca_reels
        busca_reels.gravar_faixa(video, pasta / nome)   # já põe a música
    else:
        from . import ze_textos
        try:   # frase do roteiro gravada na tela (assets/ze/textos.json): quase todo mundo assiste sem som
            if e_tatu(video.name):   # arte própria do arqui-inimigo do Zé (src/tatu_arte.py)
                from . import tatu_arte
                com_texto = tatu_arte.gravar(video, pasta / nome)
            else:
                com_texto = not ANA and ze_textos.gravar(video, pasta / nome)
        except Exception as e:
            print(f"::warning::Texto na tela não entrou ({e}); o vídeo sai sem ele.")
            com_texto = False
        if not com_texto:
            shutil.copy(video, pasta / nome)
    com_trilha = "comtrilha" in video.name   # *_comtrilha.mp4 já tem trilha própria: não põe música
    # Ana: todo vídeo sem _comtrilha recebe música. Zé: só os marcados _semtrilha (os antigos já têm música gravada).
    precisa_musica = (not com_trilha) and (ANA or "semtrilha" in video.name) and not marco and not itens and not especial
    if MUSICA_LIGADA and not busca and precisa_musica:   # põe musiquinha (mais baixa quando ela fala)
        musicas = escolher_musicas({"id": video.name}, _duracao(pasta / nome))
        if musicas:
            try:
                tmp = pasta / f"tmp-{nome}"
                _com_musica(pasta / nome, musicas, tmp)
                tmp.replace(pasta / nome)
                print(f"🎵 Música: {' → '.join(m.stem for m in musicas)}")
            except Exception as e:
                print(f"::warning::Música não entrou ({e}); o vídeo sai só com a voz.")
    n = len(dados["posts"])
    if especial:
        leg = especial["legenda"]
    elif marco:
        leg = marcos.legenda(marco)
    elif busca:
        from . import busca_reels
        leg = busca_reels.LEGENDAS[0] + "\n\n" + busca_reels.HASHTAGS
    elif ANA:
        leg = _legenda_propria(n) + "\n\n" + PEDIDO_ANA + "\n\n" + HASHTAGS_ANA
    elif itens:
        from . import ze_vitrine
        leg = ze_vitrine.legenda(itens, _legenda_propria(n))
    elif e_tatu(video.name):
        leg = legenda_tatu(video.name)
    elif produto:
        leg = legenda_produto(produto, n)
    else:   # 01/01/2027: um CTA só (segue); a Busca do Zé e o link da bio ficam na bio
        leg = _legenda_propria(n) + "\n\n" + HASHTAGS
    ARQ_PROX.write_text(json.dumps({"arquivo": f"midia/{nome}", "video": video.name, "legenda": leg, "marco": marco,
                                    "itens": itens, "produto": produto},
                                   ensure_ascii=False), encoding="utf-8")
    print(f"🎬 Post {'da Ana' if ANA else 'do Zé'} preparado: {video.name}" + (" (com 3 produtos)" if itens else "")
          + (" (produto na legenda)" if produto else ""))
    _saida("tem_post", "true")


def publicar():
    from . import facebook, instagram, youtube
    from .garimpar import FMT
    from .postar import _esperar_url, legenda_facebook
    prox = json.loads(ARQ_PROX.read_text(encoding="utf-8"))
    base = (os.getenv("PAGES_URL") or "").rstrip("/")
    url = f"{base}/{prox['arquivo']}"
    _esperar_url(url)
    ig_id = instagram.conferir_conta()["user_id"]
    itens = prox.get("itens")
    from . import ze_vitrine
    cont = instagram.criar_container(ig_id, prox["legenda"], video_url=url,
                                     thumb_offset=ze_vitrine.CAPA_MS if itens
                                     else (7000 if e_tatu(prox["video"]) else None))   # capa com produto / Tatu com selo
    instagram.aguardar_container(cont)
    media = instagram.publicar(ig_id, cont)
    reg = {"video": prox["video"], "postado_em": _agora().strftime(FMT), "id_post": media,
           "permalink": instagram.permalink(media), "status": "postado"}
    if itens:
        reg["vitrine"] = [it["id"] for it in itens]
    produto = prox.get("produto")
    if produto:
        reg["produto"] = produto["id"]
    dados = _carregar()
    dados["posts"].append(reg)
    _salvar(dados)
    if itens:   # "QUERO 2" nos comentários → link do 2º no direct; produtos saem da fila
        ze_vitrine.registrar(media, reg["permalink"], itens)
        print(f"🛍️  Reels com {len(itens)} produtos registrado para o QUERO N.")
    if produto:   # "QUERO 1" nos comentários → link no direct; o produto sai da fila (não repete no carrossel)
        ze_vitrine.registrar(media, reg["permalink"], [produto])
        print("🛍️  Reels com produto na legenda registrado para o QUERO 1.")
    if prox.get("marco"):
        from . import marcos
        marcos.registrar(prox["marco"], media)
        print(f"🎉 Marco de {prox['marco']} seguidores comemorado.")
    ARQ_PROX.unlink(missing_ok=True)
    print(f"✅ {'Ana' if ANA else 'Zé'} publicado no Instagram ({config.ARROBA}): {reg['permalink'] or media}")
    try:
        cs = instagram.criar_story(ig_id, video_url=url)
        instagram.aguardar_container(cs)
        instagram.publicar(ig_id, cs)
        print("📲 Também no story.")
    except Exception as e:
        print(f"::warning::Story do Zé falhou: {e}")
    if ANA:   # a Ana só tem Instagram (Facebook e YouTube são do Garimpo VIP)
        _salvar(dados)
        return
    try:   # TikTok: o vídeo vai como rascunho para o app do Fred (src/tiktok_kit.py)
        from . import tiktok_kit
        tiktok_kit.enviar_video(url, prox["legenda"])
    except Exception as e:
        print(f"::warning::TikTok do Zé falhou: {e}")
    if facebook.configurado():
        try:
            reg["fb_post"] = facebook.postar_video(url, legenda_facebook(prox["legenda"]))
            print(f"📘 Zé na página do Facebook ({reg['fb_post']}).")
            if itens or produto:
                ze_vitrine.guardar_fb(media, reg["fb_post"])
        except Exception as e:
            print(f"::warning::Facebook falhou: {e}")
    if youtube.configurado():
        try:
            corpo = prox["legenda"].split("\n\n#")[0]
            reg["yt_video"] = youtube.enviar_video(
                PASTA_SITE / prox["arquivo"],
                f"{len(itens)} achados do Zé de hoje 🤠⛏️ #shorts" if itens else "Zé Garimpo achando ofertas pra você! ⛏️ #shorts",
                f"{corpo}\n\n📣 Ofertas com link direto no Telegram: {youtube.TELEGRAM}\n\n{HASHTAGS} #shorts",
                ["zé garimpo", "achadinhos", "shopee", "ofertas"])
            print(f"▶️  Zé no YouTube Shorts: https://youtube.com/shorts/{reg['yt_video']}")
        except Exception as e:
            print(f"::warning::YouTube falhou: {e}")
    _salvar(dados)


# ------------------------------------------------------------------ 1º comentário do Zé
ARQ_COMENTARIOS = PASTA / "comentarios.json"
COMENTARIOS_PADRAO = [
    "Qual achado você quer que o Zé garimpe essa semana? Comenta aqui 👇🤠",
    "Comenta aqui o que você tá procurando que o Zé sai garimpando ⛏️👇",
    "Marca aquele amigo que precisava ver isso 😂👇",
]


def texto_comentario(video, n):
    try:
        por_video = json.loads(ARQ_COMENTARIOS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        por_video = {}
    return por_video.get(video) or COMENTARIOS_PADRAO[n % len(COMENTARIOS_PADRAO)]


def comentar():
    """Primeiro comentário do Zé no último Reels dele (puxa a conversa). Só uma vez por post; erro não derruba nada."""
    from . import instagram
    if ANA or not instagram.tem_token():
        return
    dados = _carregar()
    posts = dados.get("posts") or []
    if not posts:
        return
    reg = posts[-1]
    if reg.get("comentario") or not reg.get("id_post"):
        print("💬 O último Reels do Zé já tem o comentário dele.")
        return
    if reg.get("produto"):
        texto = COMENTARIO_PRODUTO
    elif reg.get("vitrine"):
        from . import ze_vitrine
        texto = ze_vitrine.COMENTARIO
    else:
        texto = texto_comentario(reg["video"], len(posts))
    try:
        reg["comentario"] = instagram.comentar(reg["id_post"], texto) or "ok"
        print(f"💬 Zé comentou no próprio Reels: {texto}")
    except Exception as e:
        reg["comentario_erro"] = str(e)[:300]
        print(f"::warning::Comentário do Zé não saiu: {e}")
    _salvar(dados)


if __name__ == "__main__":
    acao = {"preparar": preparar, "publicar": publicar, "comentar": comentar}.get(sys.argv[1] if len(sys.argv) > 1 else "")
    if not acao:
        print("Uso: python -m src.ze preparar|publicar")
        sys.exit(2)
    try:
        acao()
    except Exception as e:
        print(f"::error::{e}")
        sys.exit(1)
