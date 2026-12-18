"""🔎 Busca do Zé — post fixo que funciona como ferramenta de busca.

O seguidor comenta o que procura no post fixado (legenda com #BuscaDoZe). Na mesma rodada do
responder (o webhook acorda o robô na hora), o Zé busca na Shopee, AliExpress, Mercado Livre e no catálogo
das lojas oficiais da Awin (04/11/2026), escolhe até 3 achados bons
e manda no direct da pessoa (resposta privada ao comentário, com um botão por achado).
No comentário, responde em público: "Te mandei no direct!".

Vale para todo post com #BuscaDoZe na legenda: a foto fixada e os Reels do rodízio (src/busca_reels.py). A limpeza de
15 dias não o apaga, porque ela só mexe nos posts que o robô registrou.

Vale também em TODOS os Reels de oferta (últimos 7 dias): ali, o comentário que pede OUTRO produto
("procuro uma air fryer", "tem cabeceira com pés?") vira busca. "Quero", "preço", "link" ou pedido
do próprio produto do Reels continuam com o responder (link da oferta no direct).
"""
import json
import re
from datetime import timedelta

from . import cofre, config, vendas

ANA = config.PERFIL == "ana"   # 💚 Busca da Ana: mesma ferramenta, com o jeito dela e #BuscaDaAna
ARQ = config.PASTA_PERFIL / "busca_ze.json"
TAG = "buscadaana" if ANA else "buscadoze"
AVISO_ANA = "(são links de afiliada: você paga o mesmo e me ajuda a continuar caçando achadinhos 💚)"
MAX_POR_RODADA = 15
ACHADOS = 3
# 04/11/2026 (Fred): o Zé procura em todas as lojas do Garimpo e junta os 3 melhores. A Ana segue só na Shopee.
LOJAS = [l.strip() for l in __import__("os").getenv(
    "BUSCA_LOJAS", "shopee" if ANA else "shopee,mercadolivre,aliexpress,marcas").split(",") if l.strip()]
# 18/12/2026 (Fred): Mercado Livre desligado (o programa de afiliados não paga link gerado por robô)
from . import mercadolivre as _ml
if not _ml.ativo():
    LOJAS = [l for l in LOJAS if l != "mercadolivre"]
MAX_POR_LOJA = 2   # dos 3 achados, no máximo 2 da mesma loja (a pessoa vê opções de lugares diferentes)
NOME_LOJA = {"shopee": "Shopee", "aliexpress": "AliExpress", "mercadolivre": "Mercado Livre"}


def _onde(lojas=None):
    """'na Shopee' / 'na Shopee, no Mercado Livre, na AliExpress e nas lojas oficiais'."""
    nomes = {"shopee": "na Shopee", "mercadolivre": "no Mercado Livre", "aliexpress": "na AliExpress",
             "marcas": "nas lojas oficiais"}
    partes = [nomes[l] for l in (lojas or LOJAS) if l in nomes] or ["na Shopee"]
    return partes[0] if len(partes) == 1 else ", ".join(partes[:-1]) + " e " + partes[-1]


# 26/11/2026 (Fred: "se o cliente pedir mercado livre foque onde ele pedir"; Herica pediu "Iphone 17" e depois
# "Procura no mercado livre por favor"): quem cita uma loja recebe só achados dessa loja
PEDE_LOJA = (("mercadolivre", r"mercado\s*livre|mercadolivre|\b(?:no|do|pelo|pela|via|em|na|da)\s+(?:ml|meli)\b"),
             ("shopee", r"\bshop+e+\b|\bxopi\b"),
             ("aliexpress", r"\bali\s*express\b|\baliexpres+\b|\baliex\b"))


AVISO_SEM_ML = ("Oi! 🤠 No Mercado Livre eu não garimpo mais, mas procurei {onde} pra você 👇")


def pediu_ml_desligado(texto):
    """A pessoa citou o Mercado Livre, mas o ML está desligado (18/12/2026): busca nas outras lojas e avisa."""
    import re
    return not _ml.ativo() and bool(re.search(PEDE_LOJA[0][1], _norm(texto)))


def loja_pedida(texto):
    """A loja que a pessoa pediu ("procura no mercado livre", "tem na shopee?") — "" se não pediu (ou se pediu
    mais de uma, ou uma loja em que o Zé não busca)."""
    import re
    n = _norm(texto)
    achadas = [l for l, rx in PEDE_LOJA if re.search(rx, n) and l in LOJAS]
    return achadas[0] if len(achadas) == 1 else ""


def _sem_loja(texto):
    """Tira a loja do texto antes de virar termo de busca ("iphone 17 no mercado livre" → "iphone 17")."""
    import re
    t = _norm(texto)
    for _, rx in PEDE_LOJA:
        t = re.sub(r"(?:\b(?:procura|procure|busca|busque|ve|ver|olha|tem|so|somente|apenas)\s+)?"
                   r"(?:\b(?:no|na|do|da|pelo|pela|via|em)\s+)?(?:" + rx + r")", " ", t)
    return " ".join(t.split()).strip(" ,.;:-")

PUBLICAS = ["@{u} o Zé achou! ⛏️ Te mandei no direct 📩",
            "Achei, @{u}! 🤠 Confere o seu direct 📲",
            "@{u} garimpado! ⛏️ Os achados estão no seu direct 💌"]
PUBLICA_NADA = ("@{u} o Zé cavou em todas as lojas e não achou nada bom de \"{t}\" ainda 😅 "
                "Tenta com outras palavras (ex.: \"fone bluetooth\")!")
if ANA:
    PUBLICAS = ["@{u} achei! 💚 Te mandei no direct", "Prontinho, @{u}! Olha o seu direct 🥰",
                "@{u} separei uns achadinhos pra você, tá no direct ✨"]
    PUBLICA_NADA = ("@{u} procurei \"{t}\" mas não achei nada bom o bastante ainda 😕 "
                    "Me fala com outras palavras (ex.: \"bolsa transversal\") que eu tento de novo! 💚")


def _agora():
    from .garimpar import agora
    return agora()


def _fmt():
    from .garimpar import FMT
    return FMT


def carregar():
    return cofre.ler_json(ARQ, {"ids": [], "procurado_em": "", "comentarios": {}})


def salvar(d):
    limite = (_agora() - timedelta(days=60)).strftime(_fmt())
    d["comentarios"] = {k: v for k, v in d["comentarios"].items() if v.get("em", "") >= limite}
    cofre.gravar_json(ARQ, d, indent=1)   # trancado com DADOS_CHAVE (repo público)


def posts_da_busca(api, ig_id, d):
    """Todos os posts com #BuscaDoZe (foto fixada + Reels do rodízio).
    Uma vez achado, o post fica na lista para sempre (o fixado some da listagem da API com o tempo);
    a cada hora o robô olha os posts novos atrás de outro #BuscaDoZe."""
    ids = d.setdefault("ids", [])
    if d.get("id_post") and d["id_post"] not in ids:   # formato antigo (um post só)
        ids.append(d.pop("id_post"))
    d.pop("id_post", None)
    espera = timedelta(hours=1) if ids else timedelta(0)   # sem nenhum post ainda: procura toda rodada
    if not d.get("procurado_em") or d["procurado_em"] <= (_agora() - espera).strftime(_fmt()):
        d["procurado_em"] = _agora().strftime(_fmt())
        try:
            corpo = api._req("GET", f"{ig_id}/media", params={"fields": "id,caption", "limit": 50})
            for m in corpo.get("data", []):
                if TAG in (m.get("caption") or "").lower().replace(" ", "") and m["id"] not in ids:
                    ids.append(m["id"])
                    print(f"🔎 Novo post da Busca do Zé: {m['id']}")
        except Exception as e:
            print(f"⚠️  Busca do Zé: não consegui listar os posts ({e})")
    # Reels do rodízio: entram direto pelo registro de quando o robô publicou (não dependem da listagem)
    arq_reels = config.PASTA_PERFIL / "busca_reels.json"
    if arq_reels.exists():
        try:
            for p in json.loads(arq_reels.read_text(encoding="utf-8")).get("posts", []):
                pid = p.get("id_post")
                if pid and p.get("status") == "postado" and pid not in ids and pid not in d.get("removidos", []):
                    ids.append(pid)
                    print(f"🔎 Reels da Busca do Zé incluído: {pid}")
                elif pid and p.get("status") == "apagado" and pid in ids:
                    ids.remove(pid)
        except Exception as e:
            print(f"⚠️  Busca do Zé: não li o registro dos Reels ({e})")
    return list(ids)


PROMPT_SEGUE = """Numa conversa de busca de produtos na Shopee, o cliente tinha pedido "{ant}" e agora escreveu: "{texto}".
Se a mensagem nova só detalha ou corrige o pedido anterior (ex.: "de adulto", "masculino", "tem maior?", "na cor preta",
"mas pra adulto"), junte os dois num termo só (ex.: "roupa motocross" + "consegue de adulto?" → "roupa motocross adulto").
Se ele descreve como o produto funciona ou para que serve, troque pelo nome certo do produto (ex.: "ferro de passar a
vapor" + "a roupa fica pendurada no cabide e passa no vapor" → "vaporizador de roupas vertical").
Se ele pediu outro produto, use só o produto novo.
Se ele dá opções com "ou" (marcas, cores), mantenha o "ou" no termo (ex.: "robô aspirador" + "mondial ou wap" →
"robô aspirador mondial ou wap"). Voltagem entra no termo como "220v", "110v" ou "bivolt" (ex.: "robô aspirador
xiaomi h50" + "preciso em 220 v" → "robô aspirador xiaomi h50 220v"). Nunca ponha preço no termo.
Responda só com JSON {{"produto": "<termo curto de busca na Shopee, 1 a 5 palavras>"}}."""


def _junta_pedido(anterior, texto, novo):
    """2/11/2026 (Allan): "Roupa de motocross" e depois "Consegue roupa de adulto?" era buscado
    como "roupa adulto", sem o motocross. Agora a continuação herda o pedido anterior."""
    import re
    from .legenda import _chamar_groq
    try:
        bruto = _chamar_groq(PROMPT_SEGUE.format(ant=anterior.replace('"', "'"),
                                                 texto=(texto or "")[:200].replace('"', "'")))
        t = str(json.loads(re.search(r"\{.*\}", bruto, re.S).group(0)).get("produto", "")).strip().lower()[:60]
        return _com_voltagem(texto, t or novo)
    except Exception as e:
        print(f"⚠️  IA não juntou com o pedido anterior ({e}); fico com '{novo}'.")
        return _com_voltagem(texto, novo or (anterior if _voltagem(texto) else ""))


def termo(texto, anterior=""):
    """No post fixo todo comentário é uma busca: a IA limpa o texto; sem IA, tira as palavras vazias.
    anterior = o que a mesma pessoa pediu há pouco (a mensagem nova pode ser só um detalhe dele)."""
    from . import pedidos
    if config.GROQ_API_KEY:
        t = pedidos._refinar({"texto": texto, "termo": ""})
        if t is not None:
            return _junta_pedido(anterior, texto, t) if (t and anterior) else _com_voltagem(texto, t)
    return _com_voltagem(texto, pedidos.termo_do_comentario(texto, exigir_pedido=False))


def _com_voltagem(texto, t):
    """A IA limpa o termo e às vezes tira o "220v" que a pessoa pediu: volta com ele (25/11/2026, Lorena)."""
    v = _voltagem(texto)
    if not t or not v or _voltagem(t):
        return t
    return f"{t} {v if v == 'bivolt' else v + 'v'}"


PRECO_MAX = float(__import__("os").getenv("BUSCA_PRECO_MAX", "0"))   # 0 = sem limite de preço na Busca do Zé
ACESSORIOS = set("""capa capinha case pelicula peliculas protetor protecao carregador carregadores cabo cabos
suporte suportes tomada adaptador adaptadores refil refis pecas peca reposicao kit kits bolsa bolsinha estojo
porta organizador adesivo adesivos skin skins alca cordao chaveiro tampa tampas filtro filtros escova escovas
lente lentes bateria baterias fonte controle capas lencol lencois fronha fronhas colcha colchas edredom
cobertor manta saia""".split())
# palavras que não contam como "começo do nome" (o produto pedido tem que vir logo no início do título)
VAZIAS = set("""de do da dos das para pra com sem e o a os as em no na kit novo nova original oferta promocao
jogo conjunto super top premium lancamento envio imediato pronta entrega frete gratis""".split())
# palavras genéricas do pedido: não precisam estar no nome ("roupa motocross" → "Conjunto Calça Camisa Motocross")
GENERICAS = set("roupa roupinha produto coisa item artigo adulto adulta".split())
# público infantil: se o pedido não fala de criança, esses produtos não servem (2/11/2026, motocross infantil)
INFANTIL = set("infantil infantis crianca criancas kid kids bebe bebes baby menino menina meninos meninas juvenil mirim".split())
POSICAO_MAX = 4   # o núcleo do pedido tem que estar entre as 4 primeiras palavras que contam do nome
PREPOSICOES = r"(?:para|pra|p/|de|do|da|no|na|em|com)"


def _norm(txt):
    import unicodedata
    return unicodedata.normalize("NFKD", txt or "").encode("ascii", "ignore").decode().lower()


def _raiz(p):
    """Singular aproximado: 'celulares' → 'celular', 'panelas' → 'panela'."""
    for suf, troca in (("oes", "ao"), ("aes", "ao"), ("res", "r"), ("zes", "z"), ("is", "l"), ("s", "")):
        if len(p) > 4 and p.endswith(suf):
            return p[: -len(suf)] + troca
    return p


def _palavras(txt):
    import re
    return [_raiz(p) for p in re.findall(r"[a-z0-9]+", _norm(txt))]


VERSOES = set("fe ultra plus pro max lite mini edge neo".split())   # "S25" ≠ "S25 FE" / "S25 Ultra"


def _outra_versao(nome_p, ped_p):
    """Pediu um modelo exato (palavra com letra e número, ex.: "s25", "a15") e o produto é outra
    versão dele (FE, Ultra, Plus, "+"...). 7/11/2026 (Bruno: "quero só o S25, nem FE nem Ultra")."""
    import re
    modelos = [p for p in ped_p if re.search(r"[a-z]", p) and re.search(r"\d", p)]
    for m in modelos:
        if m not in nome_p:
            continue
        i = nome_p.index(m)
        depois = nome_p[i + 1:i + 2]
        if depois and depois[0] in VERSOES and depois[0] not in ped_p:
            return True
    return False


VOLTS = re.compile(r"\b(110|127|220)\s*(?:v|volts?)\b|\bbivolt\b")


def _voltagem(txt):
    """'220v', '220 v', '220 volts' → '220'; '127' conta como '110'; 'bivolt' → 'bivolt'; nada → ''."""
    m = VOLTS.search(_norm(txt))
    if not m:
        return ""
    return "bivolt" if not m.group(1) else ("110" if m.group(1) == "127" else m.group(1))


def _voltagem_serve(nome, pedida):
    """25/11/2026 (Lorena: "Robô aspirador xiaomi h50" e depois "Preciso em 220 v"): bivolt serve para 110 e 220;
    produto sem voltagem no nome passa (a IA confere); só sai o que diz outra voltagem."""
    n = _norm(nome)
    if not pedida or "bivolt" in n:
        return True
    achadas = {"110" if v == "127" else v for v in re.findall(r"\b(110|127|220)\s*(?:v|volts?)\b", n)}
    if pedida == "bivolt":
        return not achadas or len(achadas) > 1
    return not achadas or pedida in achadas


def relevante(nome, t):
    """O produto É o que a pessoa pediu? Todas as palavras do pedido no nome, e não pode ser
    acessório "de/para" a coisa pedida (capinha de celular, suporte para celular...)."""
    import re
    volt = _voltagem(t)
    if volt:   # voltagem não precisa estar escrita igual no nome: bivolt serve para 220v
        if not _voltagem_serve(nome, volt):
            return False
        t = VOLTS.sub(" ", _norm(t))
    pedido = [p for p in _palavras(t) if len(p) > 2 and p not in ("para", "pra", "com", "sem")]
    pedido = [p for p in pedido if p not in GENERICAS] or pedido
    nome_p = _palavras(nome)
    if not pedido or not all(any(n.startswith(p) for n in nome_p) for p in pedido):
        return False
    if _outra_versao(nome_p, _palavras(t)) or ("+" in nome and "+" not in t and any(
            re.search(rf"\b{re.escape(m)}\s*\+", _norm(nome)) for m in _palavras(t)
            if re.search(r"[a-z]", m) and re.search(r"\d", m))):
        return False
    # "cama casal" ≠ "Lençol Queen 400 Fios ... Cama Casal": o que a pessoa pediu tem que ser
    # o próprio produto, ou seja, aparecer no começo do título, não só citado no meio/fim.
    cabeca = [n for n in nome_p if not n.isdigit() and n not in VAZIAS][:POSICAO_MAX]
    if not any(n.startswith(pedido[0]) for n in cabeca):
        return False
    if cabeca[0].startswith(pedido[0]):        # nome já começa pelo que foi pedido ("Kit 2 Travesseiros")
        return True
    if not (set(pedido) & ACESSORIOS):          # pediu o produto, não um acessório
        if set(nome_p[:4]) & ACESSORIOS:         # nome começa com o acessório ("Capa ... celular")
            return False
        nucleo = re.escape(pedido[0])
        if re.search(rf"\b{PREPOSICOES}\s+(?:o\s+|a\s+|seu\s+|sua\s+)?{nucleo}", _norm(nome)):
            return False                          # "... para celular", "... de celular"
    return True


def _infantil(txt):
    return bool(set(_palavras(txt)) & INFANTIL)


def _plat(o):
    return o.get("plataforma") or "shopee"


def _eh_marca(o):
    from . import marcas
    return marcas.eh_marca(o)


def _aceitavel(o, rigoroso=True):
    """rigoroso: True (padrão), False (um pouco mais solto) ou "livre" (outros vendedores, só quando a pessoa
    aceitou ver sem garantia de qualidade — 20/11/2026, Fred)."""
    nome = o["nome"].lower()
    if not (o["link_afiliado"] and o["imagem"] and 0 < o["preco"] and (not PRECO_MAX or o["preco"] <= PRECO_MAX)
            and not any(p in nome for p in config.PALAVRAS_PROIBIDAS)):
        return False
    if rigoroso == "livre":
        if _eh_marca(o):
            return True
        if _plat(o) == "mercadolivre":
            return (o.get("posicao") or 99) <= 30
        if _plat(o) == "aliexpress":
            from . import aliexpress
            if aliexpress.recusa_extra(o):
                return False
        return o["nota"] >= 4.0 and o["vendas"] >= 1
    if _eh_marca(o):          # loja oficial (Awin): não tem nota nem vendas, a marca é a garantia
        return True
    if _plat(o) == "mercadolivre":   # catálogo do ML não mostra nota/vendas: vale a posição na busca
        return (o.get("posicao") or 99) <= (6 if rigoroso else 12)
    if _plat(o) == "aliexpress":
        from . import aliexpress
        if aliexpress.recusa_extra(o):
            return False
    if rigoroso:
        return o["nota"] >= 4.5 and o["vendas"] >= 50
    return o["nota"] >= 4.3 and o["vendas"] >= 10


PROMPT_IA = """Um cliente pediu numa loja online: "{t}".
Abaixo, produtos encontrados (número: nome — preço). Quais SÃO o próprio produto que ele pediu?
Não conta acessório, peça, capa, suporte, refil, nem produto de outro tipo que só cita a palavra
(ex.: pediu "cama casal" → lençol, colcha ou protetor "para cama casal" NÃO servem; só a cama).
Respeite as características do pedido (adulto ou infantil, masculino ou feminino, tamanho, cor, voltagem):
produto bivolt serve para qualquer voltagem pedida (110 V, 127 V ou 220 V), e se o nome não diz a voltagem ele
pode servir; só tire o que diz outra voltagem;
se ele não pediu infantil/criança, produto infantil NÃO serve; se pediu adulto, só adulto.
Entenda o pedido pelo uso mais comum do produto: "projetor parede" é projetor de imagem/vídeo (de filme,
de ligar no celular), NÃO projetor de estrelas/galáxia, luminária ou luz decorativa; versão de
brinquedo, decorativa ou miniatura só serve se ele pediu assim.
Confira o preço: barato demais para ser o produto de verdade (ex.: "notebook" por R$ 30) é peça,
miniatura ou anúncio enganoso e NÃO serve.{fotos}
Modelo exato: se ele pediu "S25", S25 FE, S25 Ultra ou S25+ NÃO servem (só se ele pediu essa versão).
Na dúvida, deixe de fora: é melhor mandar 1 produto certo do que 3 errados.
Responda só com JSON {{"ok": [números]}}, do mais adequado para o menos.

{lista}"""
FOTOS_IA = "\nAs fotos vêm na mesma ordem dos números: use a foto para ver o que o produto realmente é."


def _miniatura(url):
    """Foto pequena do produto em base64 (a Shopee serve a miniatura com _tn no fim)."""
    import base64
    import requests
    try:
        if "susercontent.com/file/" in url and not url.endswith("_tn"):
            url += "_tn"
        elif "alicdn.com" in url and url.endswith((".jpg", ".png", ".webp")):
            url += "_220x220.jpg"          # AliExpress: miniatura pelo próprio CDN
        elif "mlstatic.com" in url:
            url = url.replace("-O.", "-I.")   # Mercado Livre: versão pequena da foto
        r = requests.get(url, timeout=10)
        if r.ok and r.content and len(r.content) < 400_000:
            return base64.b64encode(r.content).decode()
    except Exception:
        pass
    return None


def _ia_gemini(t, ofs, lista):
    """Gemini olhando nome, preço e FOTO de cada produto. None se não respondeu."""
    import os
    import re
    import requests
    chave = (os.getenv("GEMINI_API_KEY") or "").strip()
    if not chave:
        return None
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(8) as ex:
        fotos = list(ex.map(_miniatura, [o["imagem"] for o in ofs]))
    partes = [{"text": PROMPT_IA.format(t=t.replace('"', "'"), lista=lista, fotos=FOTOS_IA)}]
    for i, f in enumerate(fotos):
        partes.append({"text": f"Foto do produto {i}:"})
        if f:
            partes.append({"inline_data": {"mime_type": "image/jpeg", "data": f}})
        else:
            partes.append({"text": "(sem foto)"})
    import time
    from .radar_virais import _modelos_gemini, config_geracao   # os "flash" que a chave enxerga, do mais novo ao mais velho
    try:
        modelos = [m for m in _modelos_gemini(chave) if "lite" not in m][:4] or ["gemini-2.5-flash"]
    except Exception:
        modelos = ["gemini-2.5-flash"]
    if _ia_usada[1] >= 2:   # o Gemini já falhou 2x nesta rodada (cota grátis acabou): vai direto pro Groq
        return None
    inicio = time.time()
    for modelo in modelos[:3]:   # o plano grátis vive dando 429/503: no máximo ~30 s e segue com o Groq
        if time.time() - inicio > 30:
            break
        try:
            r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{modelo}:generateContent",
                              params={"key": chave}, timeout=25,
                              json={"contents": [{"parts": partes}],
                                    "generationConfig": config_geracao(modelo, 0.1)})
            if r.status_code != 200:
                print(f"⚠️  Gemini {modelo}: HTTP {r.status_code} {' '.join(r.text[:200].split())[:120]}")
                continue
            bruto = r.json()["candidates"][0]["content"]["parts"][0]["text"]
            nums = json.loads(re.search(r"\{.*\}", bruto, re.S).group(0)).get("ok", [])
            print(f"👁️  Busca conferida pelo Gemini ({modelo}, {sum(1 for f in fotos if f)} fotos).")
            _ia_usada[1] = 0
            _ia_usada[0] = modelo
            return [ofs[int(n)] for n in nums if str(n).isdigit() and int(n) < len(ofs)]
        except Exception as e:
            print(f"⚠️  Gemini {modelo} não conferiu ({str(e)[:100]})")
    _ia_usada[1] += 1
    return None


_ia_usada = ["", 0]   # [IA que conferiu a última busca, falhas seguidas do Gemini nesta rodada]


def _filtro_ia(t, ofs):
    """A IA confere se cada produto é mesmo o pedido: Gemini com as fotos; se falhar, Groq só pelos nomes.
    None se nenhuma IA respondeu."""
    if not ofs:
        return None
    import re
    lista = "\n".join(f"{i}: {o['nome'][:110]} — R$ {o['preco_fmt']}" for i, o in enumerate(ofs))
    _ia_usada[0] = ""
    r = _ia_gemini(t, ofs, lista)
    if r is not None or not config.GROQ_API_KEY:
        return r
    from .legenda import _chamar_groq
    try:
        bruto = _chamar_groq(PROMPT_IA.format(t=t.replace('"', "'"), lista=lista, fotos=""))
        nums = json.loads(re.search(r"\{.*\}", bruto, re.S).group(0)).get("ok", [])
        _ia_usada[0] = "groq"
        return [ofs[int(n)] for n in nums if str(n).isdigit() and int(n) < len(ofs)]
    except Exception as e:
        print(f"⚠️  IA não conferiu a busca ({e}); fico só com as regras.")
        return None


def _pontos(o):
    """2/11/2026 (Fred): primeiro o melhor para o cliente (avaliação e vendas = vendedor de confiança);
    entre os confiáveis, a melhor comissão; sem teto de preço.
    04/11/2026: loja oficial vale como vendedor de confiança (nota 4,8 e 2.000 vendas); no Mercado Livre,
    que não mostra nota nem vendas, o 1º da busca vale 3.000 vendas, o 2º 1.500, o 3º 1.000...
    e do 4º em diante só "confiável"."""
    if _eh_marca(o):
        return (True, True, 2000 * 4.8 + o["comissao"] * 30)
    if _plat(o) == "mercadolivre":
        pos = o.get("posicao") or 99
        return (pos <= 3, True, 3000 / pos * 4.8 + o["comissao"] * 30)
    confiavel = o["nota"] >= 4.7 and o["vendas"] >= 100
    return (o["nota"] >= 4.8 and o["vendas"] >= 100, confiavel and o["comissao"] >= 3,
            min(o["vendas"], 5000) * o["nota"] + o["comissao"] * 30)


def _mesmo_produto(a, b):
    """Dois anúncios do mesmo produto (outra loja, outra cor, título quase igual)?"""
    from difflib import SequenceMatcher
    pa = {w for w in _palavras(a["nome"]) if len(w) > 2}
    pb = {w for w in _palavras(b["nome"]) if len(w) > 2}
    if pa and pb and len(pa & pb) / len(pa | pb) >= 0.6:
        return True
    return SequenceMatcher(None, _norm(a["nome"])[:80], _norm(b["nome"])[:80]).ratio() >= 0.8


def _sem_repetidos(ofs):
    """Mantém a ordem, mas junta anúncios do mesmo produto e fica com o mais barato."""
    escolhidos = []
    for o in ofs:
        for i, e in enumerate(escolhidos):
            if _mesmo_produto(o, e):
                if o["preco"] < e["preco"]:
                    escolhidos[i] = o
                break
        else:
            escolhidos.append(o)
    return escolhidos


def _da_shopee(t):
    from . import shopee
    from .garimpar import normalizar
    nos = []
    sem_genericas = " ".join(p for p in t.split() if _raiz(_norm(p)) not in GENERICAS)
    buscas = [t] + ([sem_genericas] if sem_genericas and sem_genericas != t else [])
    for busca in buscas:   # "roupa motocross adulto" também busca "motocross" (vendedor não escreve "roupa")
        for pagina, ordem in ((1, 1), (2, 1), (1, 2)):
            for tentativa in (1, 2, 3):   # a Shopee às vezes devolve "System Error" (10000) e na hora seguinte funciona
                try:
                    nos += shopee.buscar_ofertas(busca, pagina, 50, ordem)
                    break
                except Exception as e:
                    print(f"⚠️  Shopee '{busca}' (página {pagina}, ordem {ordem}, tentativa {tentativa}): {str(e)[:100]}")
                    if "10000" not in str(e) or tentativa == 3:
                        break
                    import time
                    time.sleep(2 * tentativa)
    return [normalizar(n, "busca", t) for n in nos]


def _da_aliexpress(t):
    from . import aliexpress
    if not aliexpress.configurado():
        return []
    nos = []
    for ordem in ("LAST_VOLUME_DESC", "SALE_PRICE_ASC"):
        try:
            nos += aliexpress.buscar_produtos(t, 1, ordem, 50)
        except Exception as e:
            print(f"⚠️  AliExpress '{t}' ({ordem}): {str(e)[:100]}")
    return [aliexpress.normalizar(p, "busca", t) for p in nos]


def _das_marcas(t):
    """Catálogo das lojas oficiais (Awin). A Arno tem feed parado: preço e estoque conferidos na loja."""
    from . import awin, marcas
    if not awin.configurado():
        return []
    ofs = [dict(o, palavra=t) for o in awin.produtos() if relevante(o["nome"], t)]
    ofs.sort(key=lambda o: (o.get("desconto") or 0, o["comissao"]), reverse=True)
    saida = []
    for o in ofs:
        if len(saida) >= 3:
            break
        if marcas.MARCAS.get(o["plataforma"], {}).get("conferir_site") and awin._conferir_site(o) in ("sumiu", "erro"):
            continue
        saida.append(o)
    return saida


def _do_mercadolivre(t):
    from . import mercadolivre
    if not mercadolivre.configurado():
        return []
    return mercadolivre.buscar(t, quantos=12)


FONTES = {"shopee": _da_shopee, "aliexpress": _da_aliexpress, "marcas": _das_marcas,
          "mercadolivre": _do_mercadolivre}
POR_LOJA_NA_IA = {"shopee": 12, "aliexpress": 5, "marcas": 3, "mercadolivre": 6}   # quantos de cada loja a IA confere


def _buscar_lojas(t, lojas):
    """Busca nas lojas ao mesmo tempo. Uma loja que falhar fica de fora, as outras seguem."""
    from concurrent.futures import ThreadPoolExecutor
    lojas = [l for l in lojas if l in FONTES]
    if "mercadolivre" in lojas:   # pega o token antes das buscas paralelas
        try:
            from . import mercadolivre
            if mercadolivre.configurado():
                mercadolivre.access_token()
        except Exception as e:
            print(f"⚠️  Mercado Livre fora desta busca: {str(e)[:120]}")
            lojas.remove("mercadolivre")

    def roda(loja):
        try:
            return FONTES[loja](t)
        except Exception as e:
            print(f"⚠️  {NOME_LOJA.get(loja, loja)} falhou na busca '{t}': {str(e)[:120]}")
            return []
    with ThreadPoolExecutor(len(lojas) or 1) as ex:
        return dict(zip(lojas, ex.map(roda, lojas)))


def _loja(o):
    return "marcas" if _eh_marca(o) else _plat(o)


def preco_teto(texto):
    """18/11/2026 (Vanessa: "Preço abaixo de 350,00"): o teto de preço que a pessoa escreveu (0 = nenhum)."""
    import re
    m = re.search(r"\b(?:abaixo|menos|ate|max\w*|no maximo|inferior|nao passe|nao passar|mais barato)\s*"
                  r"(?:de|que|a|do que)?\s*(?:r\$\s*)?(\d{1,3}(?:\.\d{3})*|\d+)(?:,\d{1,2})?\s*(?:reais|r\$|conto)?",
                  _norm(texto))
    if not m:
        return 0
    v = float(m.group(1).replace(".", ""))
    return v if 10 <= v <= 100000 else 0


def _alternativas(t):
    """18/11/2026 (Vanessa: "robô aspirador mondial ou wap"): "a ou b" no termo vira duas buscas
    ("robô aspirador mondial", "robô aspirador wap"); juntas numa só, nenhum produto tem as duas marcas."""
    import re
    if not re.search(r"\S+ ou \S+", t or ""):
        return [t]
    return [re.sub(r"\s+", " ", re.sub(r"(\S+) ou (\S+)", r"\%d" % i, t, count=1)).strip() for i in (1, 2)]


def _juntar_opcoes(listas):
    """Os achados de cada opção, alternando (1º de cada, depois 2º...), sem repetir e no máx. 2 por loja."""
    escolhidos, vistos, n_loja = [], set(), {}
    for rodada in range(ACHADOS):
        for ofs in listas:
            if rodada < len(ofs):
                o = ofs[rodada]
                if o["id"] in vistos or n_loja.get(_loja(o), 0) >= MAX_POR_LOJA:
                    continue
                vistos.add(o["id"])
                n_loja[_loja(o)] = n_loja.get(_loja(o), 0) + 1
                escolhidos.append(o)
    return escolhidos[:ACHADOS]


def escolhidos(pedido):
    """19/11/2026 (Fred: "manda os dois robôs pra Vanessa"): envio manual de produtos ESCOLHIDOS.
    pedido = "escolher: busca 1 :: palavras do nome ; busca 2 :: palavras do nome". Em cada busca fica o melhor
    produto (vendedor aceitável) cujo nome tem todas as palavras."""
    ofs = []
    for parte in pedido.split(":", 1)[1].split(";"):
        busca, _, palavras = parte.partition("::")
        busca, teto = _sem_teto(busca.strip())
        chaves = [_norm(p) for p in palavras.split()] or _palavras(busca)
        por_loja = _buscar_lojas(busca, list(LOJAS))
        bons = [o for v in por_loja.values() for o in v
                if all(c in _norm(o["nome"]) for c in chaves) and _aceitavel(o, False)
                and (not teto or o["preco"] <= teto) and o["id"] not in {x["id"] for x in ofs}]
        if bons:
            ofs.append(max(bons, key=_pontos))
        else:
            print(f"::warning::Nada com {chaves} em '{busca}'.")
    return ofs[:ACHADOS]


def achados(t, lojas=None, preco_max=0, livre=False):
    """Até 3 produtos que SÃO o que a pessoa pediu, juntando as lojas (Shopee, Mercado Livre, AliExpress e
    lojas oficiais): busca por relevância (e mais vendidos), regras contra acessórios, e a IA confere a lista final.
    preco_max: teto que a pessoa pediu ("abaixo de 350") — 0 = sem teto."""
    alternativas = _alternativas(t)
    if len(alternativas) > 1:   # "aspirador mondial ou wap": uma busca por opção, juntando no fim
        return _juntar_opcoes([achados(a, lojas, preco_max, livre) for a in alternativas])
    lojas = list(lojas or LOJAS)
    # 25/11/2026 (Lorena): busca sem a voltagem ("220v" esconde os bivolt); o filtro relevante() confere a voltagem
    busca = " ".join(VOLTS.sub(" ", t).split()) if _voltagem(t) else t
    por_loja = _buscar_lojas(busca or t, lojas)
    vistos, unicos = set(), []
    for o in (o for ofs in por_loja.values() for o in ofs):
        if o["id"] not in vistos:
            vistos.add(o["id"])
            unicos.append(o)
    certos = [o for o in unicos if relevante(o["nome"], t)]
    if preco_max:   # 18/11/2026 (Vanessa: "preço abaixo de 350,00")
        certos = [o for o in certos if 0 < o["preco"] <= preco_max]
    if not _infantil(t):   # pediu "roupa motocross" (ou "de adulto"): nada de roupa de criança
        certos = [o for o in certos if not _infantil(o["nome"])]
    contagem = {l: len(v) for l, v in por_loja.items()}
    for rigoroso in (("livre",) if livre else (True, False)):
        bons = []
        for loja in lojas:   # os melhores de cada loja vão para a IA conferir juntos
            da_loja = sorted((o for o in certos if _loja(o) == loja and _aceitavel(o, rigoroso)), key=_pontos, reverse=True)
            bons += da_loja[:POR_LOJA_NA_IA.get(loja, 5)]
        if not bons:
            continue
        print(f"🛒 '{t}': encontrados {contagem}, para conferir {[(l, sum(1 for o in bons if _loja(o) == l)) for l in lojas]}")
        bons.sort(key=_pontos, reverse=True)
        conferidos = _filtro_ia(t, bons)
        if conferidos is not None:   # a IA decide o que serve; a ordem continua a da qualidade
            bons = sorted(conferidos, key=_pontos, reverse=True)
        bons = _sem_repetidos(bons)   # mesmo produto em duas lojas: fica o mais barato
        escolhidos, n_loja = [], {}
        teto_loja = ACHADOS if len(lojas) == 1 else MAX_POR_LOJA   # pediu uma loja: os 3 podem ser dela
        for o in bons:
            if n_loja.get(_loja(o), 0) < teto_loja:
                escolhidos.append(o)
                n_loja[_loja(o)] = n_loja.get(_loja(o), 0) + 1
        if escolhidos:
            return escolhidos[:ACHADOS]
    print(f"🛒 '{t}': encontrados {contagem}, relevantes {len(certos)}, nenhum passou nos filtros.")
    return []


def _resumo(ofs):
    """O que foi mandado, para a revisão (python -m src.busca_ze revisar)."""
    return {"enviados": [f"{_nome_loja(o)} | {o['nome'][:90]} | R$ {o['preco_fmt']} | {_selo(o, True)} | "
                         f"com. R$ {o['comissao']:.2f}" for o in ofs], "ia": _ia_usada[0] or "regras"}


def _nome_loja(o):
    from . import marcas
    return f"{marcas.nome(o)} oficial" if _eh_marca(o) else NOME_LOJA.get(_plat(o), _plat(o))


def _selo(o, interno=False):
    """O que garante o achado: nota e vendas; loja oficial; no Mercado Livre, frete grátis/Full (e, só no
    relatório, a posição na busca)."""
    if _eh_marca(o):
        return "loja oficial"
    if _plat(o) == "mercadolivre":
        extras = [x for x, ok in (("frete grátis", o.get("frete_gratis")), ("Full", o.get("full"))) if ok]
        return ", ".join(([f"{o.get('posicao')}º na busca"] if interno else []) + extras) or "Mercado Livre"
    vendas_txt = f"{o['vendas']:,}".replace(",", ".")
    nota = f"{o['nota']:.1f}".replace(".", ",")
    return f"⭐ {nota}, {vendas_txt}+ vendidos"


def _curto(nome, n=45):
    nome = " ".join(nome.split())
    return nome if len(nome) <= n else nome[:n - 1].rstrip() + "…"


def mensagem(t, ofs, lojas=None):
    linhas = [(f"Oi! 💚 Aqui é a Ana. Procurei \"{t}\" {_onde(lojas)} e separei pra você:" if ANA
               else f"Oi! 🤠 Aqui é o Zé Garimpo. Garimpei \"{t}\" {_onde(lojas)} e separei os melhores:"), ""]
    varias = len(LOJAS) > 1
    for i, o in enumerate(ofs, 1):
        intl = " 🌎 internacional" if o.get("internacional") else ""
        selo = _selo(o)
        loja = _nome_loja(o) if _eh_marca(o) or not varias or selo == "Mercado Livre" else f"{_nome_loja(o)} • "
        selo = "" if _eh_marca(o) or selo == "Mercado Livre" else selo
        linhas.append(f"{i}️⃣ {_curto(o['nome'])} — R$ {o['preco_fmt']} ({loja}{selo}){intl}")
    if config.PAGINA_BIO:
        linhas += ["", f"🔗 Os outros achados de hoje: {config.PAGINA_BIO}"]
    linhas += ["", "Toque no botão do que gostou 👇",
               (AVISO_ANA if ANA else f"(links de afiliado: você paga o mesmo e ajuda o {config.NOME_MARCA})")]
    return "\n".join(linhas)


_FOTO_OK = {}


def _abre(u):
    """A foto abre de fora (como o Instagram vai pedir)? HTTP 200 com imagem."""
    import requests
    try:
        r = requests.get(u, timeout=15, headers={"User-Agent": "facebookexternalhit/1.1"}, stream=True)
        return r.ok and (r.headers.get("content-type") or "").startswith("image/")
    except Exception:
        return False


def _foto_cartao(o):
    """19/11/2026 (Fred: "o da Arno veio sem foto"): a foto que o feed da Awin traz pode estar apagada na loja
    (Arno HS81: …/ids/165566_2 dá 404). Shopee, AliExpress e Mercado Livre vão direto; nas marcas, testa as fotos
    do feed e, se nenhuma abrir, pega a foto (og:image) da página do produto na loja."""
    import re
    import requests
    url = o.get("imagem") or ""
    if not _eh_marca(o) or re.search(r"susercontent\.com|shopee\.com|alicdn\.com|mlstatic\.com", url):
        return url
    if o["id"] in _FOTO_OK:
        return _FOTO_OK[o["id"]]
    # images2.productserve.com é a cópia da Awin: com a foto da loja apagada ela vira "sem foto disponível" (Fred 19/11)
    cands = [u for u in [url, *(o.get("imagens_feed") or {}).values()] if u and "productserve.com" not in u]
    for u in dict.fromkeys(cands):
        if _abre(u):
            _FOTO_OK[o["id"]] = u
            return u
    try:   # loja VTEX: a API pública do catálogo traz as fotos do produto (…/slug/p → imageUrl)
        m = re.match(r"^(https?://[^/]+)/([^/?]+)/p\b", o.get("pagina") or "")
        if m:
            js = requests.get(f"{m.group(1)}/api/catalog_system/pub/products/search/{m.group(2)}/p", timeout=20,
                              headers={"User-Agent": "Mozilla/5.0"}).json()
            fotos = [img.get("imageUrl") for p in js or [] for it in p.get("items", []) for img in it.get("images", [])]
            print(f"🔎 Catálogo VTEX: {len(fotos)} fotos.")
            for u in [f for f in fotos if f][:6]:
                if _abre(u):
                    _FOTO_OK[o["id"]] = u
                    print(f"📸 Foto do feed fora do ar ({o['nome'][:40]}): usei a do catálogo da loja ({u}).")
                    return u
    except Exception as e:
        print(f"⚠️  Catálogo da loja sem foto ({e}).")
    try:   # foto da página do produto: og:image e, nas lojas VTEX, as fotos …/arquivos/ids/N da galeria
        pg = requests.get(o.get("pagina") or o.get("link_afiliado"), timeout=20,
                          headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                                                 "(KHTML, like Gecko) Chrome/120 Safari/537.36"})
        html = pg.text.replace("\\u002F", "/").replace("\\/", "/")
        achadas = re.findall(r'property=["\']og:image["\'][^>]*content=["\']([^"\']+)', html) + \
            re.findall(r'content=["\']([^"\']+)["\'][^>]*property=["\']og:image', html) + \
            re.findall(r'https?://[\w.-]+/arquivos/ids/\d+[^"\'\s<>]*', html)
        og = re.findall(r'og:image["\'][^>]*content=["\']([^"\']+)', html)
        print(f"🔎 Página da loja: HTTP {pg.status_code}, {len(html)} letras, {len(achadas)} fotos, og:image={og[:2]}.")
        for u in list(dict.fromkeys(a.split("?")[0] for a in achadas))[:8]:
            if _abre(u):
                _FOTO_OK[o["id"]] = u
                print(f"📸 Foto do feed fora do ar ({o['nome'][:40]}): usei a da página da loja ({u}).")
                return u
    except Exception as e:
        print(f"⚠️  Página da loja sem foto ({e}).")
    print(f"⚠️  Nenhuma foto abre para {o['nome'][:50]}.")
    _FOTO_OK[o["id"]] = url
    return url


def _cartao(i, o):
    """Um achado em cartão (template genérico): foto, nome, preço/nota/vendas e os botões."""
    link = vendas.do_canal(o, "zebusca")
    intl = " • internacional" if o.get("internacional") else ""
    loja = f"{_nome_loja(o)} • " if len(LOJAS) > 1 or _plat(o) != "shopee" else ""
    selo = "" if _eh_marca(o) or _selo(o) == "Mercado Livre" else f" • {_selo(o).replace(', ', ' • ')}"
    botoes = [{"type": "web_url", "url": link, "title": f"🛒 Ver achado {i}"}]
    if config.PAGINA_BIO:
        botoes.append({"type": "web_url", "url": f"https://{config.PAGINA_BIO}", "title": "🔗 Achados de hoje"})
    return {"title": f"{i}. {_curto(o['nome'], 70)}",
            "subtitle": f"{loja}R$ {o['preco_fmt']}{selo}{intl} • link de afiliado"[:80],
            "image_url": _foto_cartao(o), "default_action": {"type": "web_url", "url": link}, "buttons": botoes}


def enviar_dm(api, ig_id, cid, t, ofs, destinatario=None, lojas=None):
    """Manda os achados no direct: como resposta privada a um comentário (cid) ou,
    numa conversa que a pessoa abriu, direto para ela (destinatario = id da pessoa)."""
    para = {"id": destinatario} if destinatario else {"comment_id": cid}
    texto = mensagem(t, ofs, lojas)
    try:   # 31/10/2026 (Fred): cartões com foto, lado a lado, cada um com o botão do achado e o da vitrine da bio
        return api._req("POST", f"{ig_id}/messages", json={
            "recipient": para,
            "message": {"attachment": {"type": "template", "payload": {
                "template_type": "generic", "elements": [_cartao(i, o) for i, o in enumerate(ofs, 1)]}}}})
    except Exception as e:   # uma tentativa recusada não gasta a resposta privada
        print(f"⚠️  Cartões recusados ({e}); mandando com botões.")
    botoes = [{"type": "web_url", "url": vendas.do_canal(o, "zebusca"), "title": f"🛒 Ver achado {i}"}
              for i, o in enumerate(ofs, 1)]
    try:
        return api._req("POST", f"{ig_id}/messages", json={
            "recipient": para,
            "message": {"attachment": {"type": "template", "payload": {
                "template_type": "button", "text": texto[:640], "buttons": botoes}}}})
    except Exception as e:   # plano B: texto com os links
        print(f"⚠️  Botões recusados ({e}); mandando os links no texto.")
        links = "\n".join(f"{i}️⃣ {vendas.do_canal(o, 'zebusca')}" for i, o in enumerate(ofs, 1))
        return api._req("POST", f"{ig_id}/messages", json={"recipient": para, "message": {
            "text": f"{texto.split('Toque no botão')[0].strip()}\n\n{links}\n\n"
                    + (AVISO_ANA if ANA else f"(links de afiliado: você paga o mesmo e ajuda o {config.NOME_MARCA})")}})


# ------------------------------------------------------------------ busca pelo direct
JANELA_DM = timedelta(hours=23)       # o Instagram só deixa responder até 24h depois da mensagem
SILENCIO_HUMANO = timedelta(hours=2)  # se o Fred escreveu na conversa há pouco, o robô não se mete
MARCAS_ROBO = ("Oi! 😊", "Oi! 🤠", "Oi! 💚", "Oiê!", "Oi, amiga!", "Aaah", "Prontinho!", "Oi! Esse")   # começo das mensagens automáticas (não contam como o Fred)
# 20/11/2026 (Fred): quando não acha de vendedor confiável, o Zé oferece mostrar de outros vendedores, sem garantia
PERGUNTA_OUTROS = ("Se quiser, eu te mostro outros vendedores. Como eles não passam na avaliação que eu faço "
                   "(nota e vendas), não posso garantir a qualidade: a escolha fica com você. "
                   "Quer que eu mostre? Responde SIM ou NÃO 🙂")
DM_NADA = ("Oi! 🤠 Aqui é o Zé Garimpo. Cavei \"{t}\" {onde}, mas não "
           "achei de vendedor confiável 😅 Eu só mando produto de vendedor bem avaliado e com muitas vendas, "
           "pra você não cair em furada.\n\n" + PERGUNTA_OUTROS)
DM_OUTROS = ("Oi! 🤠 Prontinho, garimpei em outros vendedores pra você 👇\n\n⚠️ Atenção: esses têm menos "
             "avaliações ou vendas, então não garanto a qualidade. Antes de comprar, confira a nota, os comentários "
             "e a reputação do vendedor na loja.")
DM_OUTROS_NADA = ("Oi! 🤠 Procurei em outros vendedores também, mas nem assim achei \"{t}\" 😕 Se quiser, me manda "
                  "com outras palavras (marca, modelo, pra que vai usar) que eu tento de novo ⛏️")
DM_OUTROS_NAO = "Oi! 🤠 Beleza! Se precisar de outra coisa, é só me mandar o nome do produto que eu garimpo ⛏️"
if ANA:
    DM_NADA = ("Oi! 💚 Aqui é a Ana. Procurei \"{t}\" na Shopee, mas não achei de vendedor confiável 😕 "
               "Só mando produto bem avaliado e com muitas vendas, por isso não te mandei nenhum agora. "
               "Me manda com outras palavras (ex.: \"bolsa transversal\", \"escova secadora\") que eu tento de novo!")
# depois dos achados no direct: confere se era isso (a resposta em até 30 min se junta ao pedido)
DM_CONFERE = ("Oi! 🤠 Era isso que você procurava? Se não for, me conta com mais detalhe "
              "(ex.: adulto ou infantil, tamanho, cor, modelo) que eu garimpo de novo! ⛏️")
if ANA:
    DM_CONFERE = ("Oi! 💚 Era isso que você procurava? Se não for, me conta com mais detalhe "
                  "(tamanho, cor, modelo...) que eu procuro de novo pra você!")
DM_OBRIGADO = ("Oi! 🤠 Disponha! Se precisar de qualquer coisa, tô aqui. É só me mandar o nome do produto "
               "que eu garimpo pra você ⛏️😉")   # 7/11/2026 (Fred: "disponha, se precisar de qualquer coisa tô aqui")
DM_DETALHE = ("Oi! 🤠 Poxa, foi mal! Me conta com mais detalhe o que você procura "
              "(ex.: adulto ou infantil, tamanho, cor, modelo, pra que vai usar) que eu garimpo de novo ⛏️")
if ANA:
    DM_OBRIGADO = ("Oi! 💚 Imagina, amiga! Disponha! Se precisar de qualquer coisa, tô aqui. É só me mandar o que procura 😉")
    DM_DETALHE = ("Oi! 💚 Ah, poxa! Me conta com mais detalhe o que você procura (tamanho, cor, modelo...) "
                  "que eu procuro de novo pra você!")
# "quero" solto no direct (sem dizer qual achado): pergunta qual; a resposta vira busca ("Bora garimpar")
DM_QUAL = ("Oi! 🤠 Aqui é o Zé Garimpo. Bora garimpar! ⛏️\n\nQual achado você quer? Me manda o nome do produto "
           "(ex.: \"câmera wi-fi\", \"kit lavabo\") que eu te mando o link aqui.\n\n"
           "Dica: comentando QUERO no post, o link chega sozinho no direct 😉")
if ANA:
    DM_QUAL = ("Oi, amiga! 💚 Bora garimpar? Qual achado você quer? Me manda o nome do produto "
               "(ex.: \"bolsa transversal\", \"escova secadora\") que eu te mando o link aqui.\n\n"
               "Dica: comentando QUERO no post, o link chega sozinho no direct 😉")


PROMPT_CONVERSA = """Você é {quem}, que responde o direct do Instagram {arroba}, uma página de achadinhos.
Como funciona: a pessoa manda aqui o nome do produto que procura e {quem} garimpa na Shopee, no Mercado Livre
e no AliExpress e manda os 3 melhores, SÓ de vendedor confiável (bem avaliado e com muitas vendas); quando não acha
de vendedor confiável, não manda nenhum. Os links são de afiliado: a pessoa paga o mesmo preço.
Também tem ofertas no feed e no canal do Telegram ({telegram}).
NUNCA prometa frete grátis, desconto, prazo, estoque, aviso futuro nem nada que você não faz. NUNCA diga que vai
procurar/garimpar e "já volta": você não volta sozinho. Se a pessoa descreveu um produto, peça o nome dele. Não invente
produto, preço ou link. Não fale de assunto fora de compras.
A página NÃO vende nada: só indica produtos das lojas. Troca, devolução, defeito, atraso na entrega, reembolso ou
qualquer problema com uma compra é resolvido direto com o vendedor, pelo app da loja onde comprou: na Shopee em
"Meus pedidos" (conversar com o vendedor ou pedir reembolso/devolução), no Mercado Livre em "Minhas compras"
e no AliExpress em "Meus pedidos" (abrir disputa). Explique isso com carinho.
Só se a pessoa pedir para falar com uma pessoa ou reclamar da própria página, diga que a equipe vai responder por aqui.

Conversa (mais antiga primeiro):
{conversa}

Escreva a próxima resposta de {quem}: curta (até 3 frases), simpática, em português do Brasil, {estilo}.
Responda só com JSON {{"resposta": "<texto da mensagem>"}}."""


def _resposta_segura(r):
    """A conversa livre não pode levar a pessoa para fora do Garimpo: alguém pode tentar fazer a IA
    escrever um link, um @, um telefone ou um pix. Só passam o Telegram do canal, a página da bio e o próprio @."""
    import re
    limpo = r.lower()
    for ok in (TELEGRAM.lower(), TELEGRAM.lower().replace("https://", ""), "https://" + str(config.PAGINA_BIO).lower(),
               str(config.PAGINA_BIO).lower(), config.ARROBA.lower()):
        if ok:
            limpo = limpo.replace(ok, "")
    proibido = (r"https?://|www\.|\b[\w-]+\.(com|br|net|org|io|me|ly|app|link|site|xyz|shop|store)\b|t\.me/|wa\.me"
                r"|@\w|\bpix\b|\(?\d{2}\)?\s?9?\d{4}[-\s]?\d{4}|\bsenha\b|\bc[oó]digo de verifica")
    return not re.search(proibido, limpo)


def _conversa_livre(texto, msgs, ig_id):
    """Resposta da IA para o que não é pedido de produto (dúvida, comentário, "entendi"...). "" se falhar."""
    if not config.GROQ_API_KEY:
        return ""
    from .legenda import _chamar_groq
    linhas = []
    for m in reversed(msgs):
        txt = (m.get("message") or "").strip()
        if txt:
            quem = "Página" if (m.get("from") or {}).get("id") == ig_id else "Cliente"
            linhas.append(f"{quem}: {txt[:300]}")
    try:
        r = _chamar_groq(PROMPT_CONVERSA.format(
            quem="Ana" if ANA else "Zé Garimpo", arroba=config.ARROBA, telegram=TELEGRAM,
            conversa="\n".join(linhas[-8:]),
            estilo="jeito de amiga, com 💚" if ANA else "jeito de garimpeiro bem-humorado, começando com \"Oi! 🤠\""))
        import re
        r = str(json.loads(re.search(r"\{.*\}", r or "", re.S).group(0)).get("resposta", "")).strip()
        if not r or len(r) > 700:
            return ""
        if not _resposta_segura(r):   # 08/11/2026 (segurança): link/@/telefone/pix estranho → não manda, avisa o Fred
            print("::warning::IA do direct escreveu link, @, telefone ou pix fora da lista; não mandei.")
            return ""
        return r if r.startswith(MARCAS_ROBO) else (("Oi! 💚 " if ANA else "Oi! 🤠 ") + r)
    except Exception as e:
        print(f"⚠️  IA da conversa no direct falhou: {e}")
        return ""


def _copia_fred(reg, pergunta, resposta):
    """Cópia da conversa livre no Telegram privado do Fred (para ele conferir se o Zé acertou)."""
    import os
    import requests
    from . import direct_telegram
    chat = os.getenv("TELEGRAM_CHAT_PRIVADO", "").strip()
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not (chat and token):
        return
    quem = f"@{reg['usuario']}" if reg.get("usuario") else "alguém"
    texto = (f"💬 O Zé respondeu sozinho no direct do {config.ARROBA}\n\n"
             f"{quem}: \"{pergunta[:400]}\"\n\n🤠 Zé: \"{resposta[:700]}\"\n\n"
             "Se estiver errado: segure esta mensagem → Responder → escreva a resposta certa. Eu mando no direct.\n\n"
             + direct_telegram.ref(config.PERFIL, reg["autor"]))
    try:
        requests.post(f"https://api.telegram.org/bot{token}/sendMessage", timeout=30,
                      data={"chat_id": chat, "text": texto, "disable_web_page_preview": "true"})
    except Exception as e:
        print(f"⚠️  Cópia da conversa no Telegram falhou: {e}")


def _avisar_fred(reg, quando):
    """Mensagem do direct que o robô não respondeu → alerta no Telegram privado do Fred."""
    import os
    import requests   # direto na API (o src.telegram puxa o Pillow, que o workflow 3 não instala)
    from . import direct_telegram
    chat = os.getenv("TELEGRAM_CHAT_PRIVADO", "").strip()
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not (chat and token):
        return
    ate = (quando + timedelta(hours=24)).strftime("%d/%m %H:%M")
    quem = f"@{reg['usuario']}" if reg.get("usuario") else "alguém"
    texto = (f"📩 Direct do {config.ARROBA} sem resposta do robô\n\n"
             f"{quem}: \"{(reg.get('texto') or '')[:300]}\"\n\nResponda até {ate} (depois o Instagram fecha a conversa).\n"
             "Para responder por aqui: segure esta mensagem → Responder → escreva. Eu mando no direct.\n\n"
             + direct_telegram.ref(config.PERFIL, reg["autor"]))
    try:
        r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage", timeout=30,
                          data={"chat_id": chat, "text": texto, "disable_web_page_preview": "true"})
        if not r.json().get("ok"):
            raise RuntimeError(r.text[:200])
    except Exception as e:
        print(f"⚠️  Alerta do direct no Telegram falhou: {e}")


def _quando(txt):
    """'2026-10-10T12:09:48+0000' → data e hora de Brasília."""
    from datetime import datetime, timezone
    from .garimpar import BRT
    try:
        return datetime.strptime(txt[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).astimezone(BRT)
    except (TypeError, ValueError):
        return None


def _conversas(api, ig_id):
    """Conversas do direct com as últimas mensagens (mais recentes primeiro)."""
    base = "id,updated_time,messages.limit(6){id,message,from,created_time%s}"
    try:   # com os anexos (prints para o "Zé, isso vale a pena?")
        corpo = api._req("GET", f"{ig_id}/conversations", params={
            "platform": "instagram", "limit": 25, "fields": base % ",attachments{image_data{url}}"})
    except Exception as e:
        print(f"⚠️  Direct: a API não aceitou ler os anexos ({str(e)[:150]}); lendo só o texto.")
        corpo = api._req("GET", f"{ig_id}/conversations", params={
            "platform": "instagram", "limit": 25, "fields": base % ""})
    return corpo.get("data", [])


def _imagem(msg):
    """URL da primeira imagem anexada à mensagem (print), se houver."""
    for a in (msg.get("attachments") or {}).get("data") or []:
        url = (a.get("image_data") or {}).get("url")
        if url:
            return url
    return None


# ------------------------------------------------------------------ perguntas prontas do direct (ice breakers)
TELEGRAM = "https://t.me/garimpovipofertas"
ATALHOS = [   # (pergunta que aparece no direct, código) — máximo 4
    ("🔎 Zé, procura um produto pra mim!", "BUSCA_ZE"),
    ("🔥 Quais as ofertas de hoje?", "OFERTAS_HOJE"),
    ("🎟️ Tem cupom hoje?", "CUPONS"),
    ("💬 Quero falar com o Garimpo VIP", "HUMANO"),
]
SILENCIO_PEDIDO = timedelta(hours=24)   # depois do "quero falar com o Garimpo VIP", o robô fica quieto


def _sem_emoji(txt):
    import re
    return re.sub(r"[^a-z0-9 ]", "", _norm(txt)).strip()


def atalho_do_texto(texto):
    alvo = _sem_emoji(texto)
    return next((cod for perg, cod in ATALHOS if _sem_emoji(perg) == alvo), None)


def configurar_atalhos(api):
    """Grava as perguntas prontas no direct da página (aparecem para quem abre a conversa pela 1ª vez)."""
    corpo = {"platform": "instagram", "ice_breakers": [
        {"locale": "default", "call_to_actions": [{"question": q, "payload": c} for q, c in ATALHOS]}]}
    ig_id = api.conferir_conta()["user_id"]
    r = api._req("POST", f"{ig_id}/messenger_profile", json=corpo)
    print(f"::notice::Perguntas do direct configuradas: {r}")
    print(api._req("GET", f"{ig_id}/messenger_profile", params={"fields": "ice_breakers"}))


def _ofertas_recentes(n=3):
    from .garimpar import carregar_fila
    ofs = [o for o in carregar_fila()["ofertas"].values()
           if o.get("status") == "postado" and o.get("link_afiliado") and o.get("postado_em")]
    return sorted(ofs, key=lambda o: o["postado_em"], reverse=True)[:n]


def responder_atalho(api, ig_id, autor, cod, d):
    """Resposta de cada pergunta pronta. Devolve a resposta da API (ou None)."""
    enviar = lambda msg: api._req("POST", f"{ig_id}/messages", json={"recipient": {"id": autor}, "message": msg})
    if cod == "BUSCA_ZE":
        return enviar({"text": "Oi! 🤠 Aqui é o Zé Garimpo. Bora garimpar! ⛏️\n\nMe diz o que você procura "
                               "(ex.: \"fone bluetooth\", \"air fryer\", \"tênis de corrida\") que eu te mando "
                               "os 3 melhores achados da Shopee, do Mercado Livre e das outras lojas."
                               + ("\n\n🤔 Viu um produto e ficou na dúvida? Me manda o link (ou um print) "
                                  "que eu te digo se vale a pena!" if config.VALE_A_PENA_ATIVO else "")})
    if cod == "OFERTAS_HOJE":
        ofs = _ofertas_recentes()
        if not ofs:
            return enviar({"text": f"Oi! 🤠 Aqui é o Zé Garimpo. As ofertas do dia saem no feed e no Telegram: {TELEGRAM} 💎"})
        linhas = ["Oi! 🤠 Aqui é o Zé Garimpo. Os últimos achados da página:", ""]
        for i, o in enumerate(ofs, 1):
            linhas.append(f"{i}️⃣ {_curto(o.get('titulo') or o.get('nome', ''))} — R$ {o['preco_fmt']}")
        linhas += ["", f"Tem muito mais no Telegram: {TELEGRAM}",
                   (AVISO_ANA if ANA else f"(links de afiliado: você paga o mesmo e ajuda o {config.NOME_MARCA})")]
        botoes = [{"type": "web_url", "url": vendas.do_canal(o, "zebusca"), "title": f"🛒 Ver achado {i}"}
                  for i, o in enumerate(ofs, 1)]
        return enviar({"attachment": {"type": "template", "payload": {
            "template_type": "button", "text": "\n".join(linhas)[:640], "buttons": botoes}}})
    if cod == "CUPONS":
        return enviar({"text": "Oi! 🤠 Aqui é o Zé Garimpo. Os cupons e campanhas da Shopee saem primeiro no "
                               f"nosso canal do Telegram, assim que a Shopee libera 🎟️\n\n👉 {TELEGRAM}\n\n"
                               "E se procura algo específico, é só me dizer o nome do produto que eu garimpo!"})
    if cod == "HUMANO":
        d.setdefault("humano", {})[autor] = _agora().strftime(_fmt())
        return enviar({"text": "Oi! 😊 Pode mandar sua mensagem que a gente responde por aqui assim que possível 💛"})
    return None


def rodar_dms(api, minha):
    """Quem manda no direct o que procura ("procuro uma air fryer") recebe os 3 achados na hora."""
    if config.PERFIL not in ("garimpo", "ana"):
        return 0
    d = carregar()
    ig_id = minha["user_id"]
    feitos_ids = d.setdefault("dms", {})
    from . import story_dm
    de_story = story_dm.tratados()   # "quero" em resposta a story: o link já foi pelo story_dm
    enviados_robo = set(d.setdefault("msgs_robo", []))
    try:
        conversas = _conversas(api, ig_id)
    except Exception as e:
        print(f"⚠️  Busca do Zé no direct: não consegui ler as conversas ({e})")
        return 0
    agora = _agora()
    feitos = 0
    for conv in conversas:
        msgs = (conv.get("messages") or {}).get("data") or []
        if not msgs:
            continue
        ultima = msgs[0]                                    # a API manda da mais nova para a mais velha
        autor = (ultima.get("from") or {}).get("id")
        imagem = _imagem(ultima)
        if not imagem and (ultima.get("from") or {}).get("id") != ig_id:
            # 18/11/2026 (Vanessa: mandou a foto de um robô aspirador e logo depois "Oi ai"): a foto que veio
            # antes do texto, sem resposta do robô no meio, também conta
            for m in msgs[1:]:
                if (m.get("from") or {}).get("id") == ig_id:
                    break
                if (imagem := _imagem(m)):
                    break
        if autor == ig_id or ultima["id"] in feitos_ids or ultima["id"] in de_story or not (ultima.get("message") or imagem):
            continue
        quando = _quando(ultima.get("created_time", ""))
        if not quando or agora - quando > JANELA_DM:
            continue
        humano = [m for m in msgs[1:] if (m.get("from") or {}).get("id") == ig_id and m["id"] not in enviados_robo
                  and m.get("message") and not m["message"].startswith(MARCAS_ROBO)]
        if humano and (q := _quando(humano[0].get("created_time", ""))) and agora - q < SILENCIO_HUMANO:
            continue                                        # o Fred está conversando: deixa com ele
        pediu_humano = d.get("humano", {}).get(autor)
        if pediu_humano and pediu_humano >= (agora - SILENCIO_PEDIDO).strftime(_fmt()):
            continue                                        # pediu para falar com gente: deixa com o Fred
        if feitos >= MAX_POR_RODADA:
            break
        from . import pedidos, vale_a_pena
        texto = ultima.get("message") or ""
        cod = atalho_do_texto(texto) if texto else None
        if cod:                                             # tocou numa pergunta pronta do direct
            try:
                r = responder_atalho(api, ig_id, autor, cod, d)
                if (r or {}).get("message_id"):
                    enviados_robo.add(r["message_id"])
                status = "atalho"
                print(f"📩 Direct: pergunta pronta {cod}.")
            except Exception as e:
                status = f"erro: {str(e)[:200]}"
                print(f"::warning::Pergunta pronta {cod}: {e}")
            feitos_ids[ultima["id"]] = {"autor": autor, "texto": texto, "atalho": cod, "status": status,
                                        "em": agora.strftime(_fmt())}
            feitos += 1
            continue
        from . import link_ze
        recentes = []   # o que a pessoa mandou desde a última resposta do robô (o link pode vir antes do "tem?")
        for m in msgs:
            if (m.get("from") or {}).get("id") == ig_id:
                break
            recentes.append(m.get("message") or "")
        com_link = " ".join(reversed(recentes))
        if not ANA and link_ze.ATIVO and link_ze.tem_link(com_link):
            # 🔗 27/11/2026 (Fred): mandou o link de um produto → o Zé devolve o mesmo produto, na mesma loja,
            # pelo link de afiliado do Garimpo
            reg = {"autor": autor, "usuario": (ultima.get("from") or {}).get("username", ""), "texto": texto,
                   "em": agora.strftime(_fmt())}
            try:
                ids, status, resumo = link_ze.responder(api, ig_id, autor, com_link)
                enviados_robo.update(i for i in ids if i)
                reg.update({"status": status, "links": resumo})
                print(f"📩 Direct: link de produto → {status} ({'; '.join(resumo)[:200]}).")
                _copia_fred(reg, com_link, f"[{status}] " + " | ".join(resumo))
            except Exception as e:
                reg["status"] = f"erro: {str(e)[:200]}"
                print(f"::warning::Link no direct: {e}")
                _avisar_fred(reg, quando)
            feitos_ids[ultima["id"]] = reg
            feitos += 1
            continue
        from . import foto_ze
        if imagem and foto_ze.ATIVO and not ANA and not vale_a_pena.tem_link(texto):
            # 📸 12/11/2026 (Fred): mandou a FOTO de um produto → o Zé reconhece e manda 3 parecidos
            dica = []   # o que a pessoa escreveu junto, logo antes da foto ("procuro esse", "tem azul?")
            for m in msgs:
                if (m.get("from") or {}).get("id") == ig_id:
                    break
                dica.append(m.get("message") or "")
            usuario = (ultima.get("from") or {}).get("username", "")
            reg = {"autor": autor, "usuario": usuario, "texto": texto or "[foto]", "imagem": True,
                   "em": agora.strftime(_fmt())}
            try:
                ids, status, t = foto_ze.responder(api, ig_id, autor, imagem,
                                                   " / ".join(x for x in reversed(dica) if x.strip()), usuario)
                enviados_robo.update(i for i in ids if i)
                reg.update({"status": status, "termo": t, "foto": True})
                if status == "nao_achou":
                    reg["oferta_outros"] = True
                print(f"📩 Direct: foto → '{t}' ({status}).")
            except Exception as e:
                reg["status"] = f"erro: {str(e)[:200]}"
                print(f"::warning::Foto no direct: {e}")
                _avisar_fred(reg, quando)
            feitos_ids[ultima["id"]] = reg
            feitos += 1
            continue
        if config.VALE_A_PENA_ATIVO and (vale_a_pena.tem_link(texto) or imagem):   # 🤔 "Zé, isso vale a pena?"
            reg = {"autor": autor, "texto": texto, "imagem": bool(imagem), "em": agora.strftime(_fmt())}
            try:
                r, status = vale_a_pena.responder(api, ig_id, autor, texto, imagem)
                if (r or {}).get("message_id"):
                    enviados_robo.add(r["message_id"])
                reg["status"] = f"vale_a_pena: {status}"
                print(f"📩 Direct: vale a pena? → {status}.")
            except Exception as e:
                reg["status"] = f"erro: {str(e)[:200]}"
                print(f"::warning::Vale a pena no direct: {e}")
            feitos_ids[ultima["id"]] = reg
            if reg["status"] != "vale_a_pena: ignorado":
                feitos += 1
            continue
        # 7/11/2026 (Bruno: "Entendi" + "Mas eu quero só o galaxy S25, nem FE nem ultra"): lê juntas as
        # mensagens seguidas da pessoa e olha a última mensagem do robô, não só a imediatamente anterior
        seguidas = []
        for m in msgs:
            if (m.get("from") or {}).get("id") == ig_id:
                break
            seguidas.append(m.get("message") or "")
        texto_todo = " / ".join(x for x in reversed(seguidas) if x.strip()) or texto
        anterior = next((m for m in msgs[1:] if (m.get("from") or {}).get("id") == ig_id), {})
        acabou_de_perguntar = ((anterior.get("from") or {}).get("id") == ig_id
                               and "Bora garimpar" in (anterior.get("message") or ""))
        # logo depois do "me diz o que você procura", qualquer resposta é a busca ("air fryer")
        # no direct, só o nome do produto já é busca ("fogão"); a IA barra "oi", "obrigado"...
        conferiu = ((anterior.get("from") or {}).get("id") == ig_id
                    and "Era isso que você procurava" in (anterior.get("message") or ""))
        ofereceu = (not ANA and (anterior.get("from") or {}).get("id") == ig_id
                    and "outros vendedores" in (anterior.get("message") or ""))
        curta = len(_norm(texto).split()) <= 4   # "sim", "quero sim", "não precisa" (pedido novo segue o fluxo normal)
        if ofereceu and curta and (_sim(texto) or _nao(texto)):   # 20/11/2026 (Fred): SIM → mostra de outros vendedores
            reg = {"autor": autor, "usuario": (ultima.get("from") or {}).get("username", ""), "texto": texto,
                   "em": agora.strftime(_fmt())}
            try:
                ids, reg["status"], reg["termo"], ofs = _responder_outros(api, ig_id, autor, feitos_ids, agora,
                                                                          _sim(texto) and not _nao(texto))
                enviados_robo.update(i for i in ids if i)
                if ofs:
                    reg.update({"achados": [o["id"] for o in ofs], **_resumo(ofs)})
                print(f"📩 Direct: outros vendedores → {reg['status']}.")
            except Exception as e:
                reg["status"] = f"erro: {str(e)[:200]}"
                print(f"::warning::Direct: outros vendedores: {e}")
                _avisar_fred(reg, quando)
            feitos_ids[ultima["id"]] = reg
            feitos += 1
            continue
        # 19/11/2026 (ferro de passar: "Não" → "me conta com mais detalhe" → "a roupa fica pendurada no cabide e
        # vc passa no vapor" virou conversa e o Zé prometeu "já volto" sem voltar): resposta ao pedido de detalhe
        # é SEMPRE detalhe da mesma busca
        pediu_detalhe = ((anterior.get("from") or {}).get("id") == ig_id
                         and (anterior.get("message") or "").strip() == DM_DETALHE.strip())
        # resposta ao "Era isso que você procurava?" continua a mesma busca, mesmo horas depois
        janela = JANELA_DM if (conferiu or pediu_detalhe) else SEGUE_PEDIDO
        anterior_t = _pedido_recente(feitos_ids, autor, agora, janela)
        # 26/11/2026 (Fred/Herica): "procura no mercado livre" → busca só na loja pedida; sem produto na
        # mensagem, é o mesmo pedido de antes nessa loja
        loja = loja_pedida(texto_todo)
        sem_ml = not loja and pediu_ml_desligado(texto_todo)   # 18/12/2026: ML desligado → outras lojas + aviso
        texto_busca = _sem_loja(texto_todo) if (loja or sem_ml) else texto_todo
        lojas = [loja] if loja else (_lojas_recentes(feitos_ids, autor, agora, janela) if anterior_t else None)
        if lojas:
            lojas = [l for l in lojas if l in LOJAS] or None
        t = ((termo(texto_busca, anterior_t) if texto_busca else "")
             if (acabou_de_perguntar or config.GROQ_API_KEY) else pedidos._termo(texto_busca))
        if (loja or sem_ml) and not t and anterior_t:
            t = anterior_t
        if not t and anterior_t and config.GROQ_API_KEY and (pediu_detalhe or _so_detalhe(texto_todo)):
            # 18/11/2026 (Vanessa: "Robô aspirador mondial" e depois "Preto ou branco. Preço abaixo de 350,00"
            # recebeu "qual achado você quer?" por causa da palavra "preço"): detalhe sem produto continua a busca
            t = _junta_pedido(anterior_t, texto_todo, "")
        if not t and not conferiu and _parece_modelo(texto):   # 7/11/2026 (Bruno: "S25" no story ficou sem resposta)
            t = _norm(texto).strip(" ?!.")
        t = _manter_ou(texto_todo, t)
        teto = preco_teto(texto_todo) or (_teto_recente(feitos_ids, autor, agora, janela) if anterior_t else 0)
        reg = {"autor": autor, "usuario": (ultima.get("from") or {}).get("username", ""), "texto": texto,
               "termo": t, "em": agora.strftime(_fmt())}
        if teto:
            reg["preco_max"] = teto
        if lojas:
            reg["lojas"] = lojas
        if not t and conferiu and not (_negou(texto) or _agradeceu(texto)):
            conferiu = False   # 7/11/2026 (Bianca: "Como funciona?" recebeu "Eu que agradeço!"): vira conversa
        if not t and conferiu:   # 2/11/2026 (Allan: "Sim obrigado" ficou sem resposta)
            resposta = DM_DETALHE if _negou(texto) else DM_OBRIGADO
            try:
                r = api._req("POST", f"{ig_id}/messages", json={"recipient": {"id": autor},
                                                                "message": {"text": resposta}})
                if (r or {}).get("message_id"):
                    enviados_robo.add(r["message_id"])
                reg["status"] = "pediu_detalhe" if resposta == DM_DETALHE else "agradeceu"
                feitos += 1
                print(f"📩 Direct: resposta ao \"era isso?\" → {reg['status']}.")
            except Exception as e:
                reg["status"] = f"erro: {str(e)[:200]}"
                print(f"::warning::Direct: não consegui responder o \"era isso?\": {e}")
                _avisar_fred(reg, quando)
            feitos_ids[ultima["id"]] = reg
            continue
        if not t:
            from .responder import pediu_link
            if pediu_link(texto) and not acabou_de_perguntar:   # "quero" solto: pergunta qual achado
                try:
                    r = api._req("POST", f"{ig_id}/messages", json={"recipient": {"id": autor},
                                                                    "message": {"text": DM_QUAL}})
                    if (r or {}).get("message_id"):
                        enviados_robo.add(r["message_id"])
                    reg["status"] = "perguntou_qual"
                    feitos += 1
                    print("📩 Direct: \"quero\" solto → perguntei qual achado.")
                except Exception as e:
                    reg["status"] = f"erro: {str(e)[:200]}"
                    print(f"::warning::Direct: não consegui perguntar qual achado: {e}")
                    _avisar_fred(reg, quando)
            else:   # 7/11/2026 (Fred): o Zé tem que entender tudo o que a pessoa escreve, não só pedido
                agradeceu = _agradeceu(texto) and "?" not in texto
                resposta = DM_OBRIGADO if agradeceu else _conversa_livre(texto_todo, msgs, ig_id)
                try:
                    if not resposta:
                        raise RuntimeError("IA não respondeu")
                    r = api._req("POST", f"{ig_id}/messages", json={"recipient": {"id": autor},
                                                                    "message": {"text": resposta}})
                    if (r or {}).get("message_id"):
                        enviados_robo.add(r["message_id"])
                    reg["status"] = "agradeceu" if agradeceu else "conversou"
                    reg["resposta"] = resposta
                    if agradeceu:
                        pass
                    elif "equipe" in resposta.lower():   # prometeu que alguém responde: avisa o Fred
                        _avisar_fred(reg, quando)
                    else:   # 7/11/2026 (Fred): cópia de toda resposta livre do Zé para ele conferir
                        _copia_fred(reg, texto_todo, resposta)
                    feitos += 1
                    print(f"📩 Direct: conversa → {resposta[:80]!r}")
                except Exception as e:
                    reg["status"] = "ignorado"
                    print(f"⚠️  Direct sem resposta do Zé ({e}); avisei o Fred.")
                    _avisar_fred(reg, quando)
            feitos_ids[ultima["id"]] = reg
            continue
        try:
            ofs = achados(t, lojas=lojas, preco_max=teto)
        except Exception as e:
            print(f"⚠️  Busca do Zé no direct '{t}' falhou: {e}")
            continue
        try:
            if ofs:
                if sem_ml:
                    try:
                        a = api._req("POST", f"{ig_id}/messages", json={"recipient": {"id": autor},
                                     "message": {"text": AVISO_SEM_ML.format(onde=_onde(lojas))}})
                        if (a or {}).get("message_id"):
                            enviados_robo.add(a["message_id"])
                    except Exception as e:
                        print(f"⚠️  Não mandei o aviso do Mercado Livre: {e}")
                r = enviar_dm(api, ig_id, None, _com_teto(t, teto), ofs, destinatario=autor, lojas=lojas)
                reg.update({"status": "entregue", "achados": [o["id"] for o in ofs], **_resumo(ofs)})
                try:   # 2/11/2026 (Fred): o Zé confere se acertou; a resposta vira detalhe da mesma busca
                    c = api._req("POST", f"{ig_id}/messages", json={"recipient": {"id": autor},
                                                                    "message": {"text": DM_CONFERE}})
                    if (c or {}).get("message_id"):
                        enviados_robo.add(c["message_id"])
                except Exception as e:
                    print(f"⚠️  Não mandei a pergunta de conferência: {e}")
            else:
                r = api._req("POST", f"{ig_id}/messages", json={"recipient": {"id": autor},
                                                                "message": {"text": DM_NADA.format(t=_com_teto(t, teto), onde=_onde(lojas))}})
                reg["status"] = "nao_achou"
                reg["oferta_outros"] = not ANA
            if (r or {}).get("message_id"):
                enviados_robo.add(r["message_id"])
            feitos += 1
            print(f"📩 Direct: '{t}' → {len(ofs)} achados.")
        except Exception as e:
            reg["status"] = f"erro: {str(e)[:200]}"
            print(f"::warning::Busca do Zé no direct: não consegui responder: {e}")
            _avisar_fred(reg, quando)
        feitos_ids[ultima["id"]] = reg
    limite = (agora - timedelta(days=30)).strftime(_fmt())
    d["dms"] = {k: v for k, v in feitos_ids.items() if v.get("em", "") >= limite}
    d["msgs_robo"] = list(enviados_robo)[-300:]
    salvar(d)
    return feitos


def _parece_modelo(texto):
    """Mensagem curta que é só um modelo de produto ("S25", "iphone 15", "ps5", "rtx 4060")."""
    import re
    t = _norm(texto).strip(" ?!.")
    return (len(t.split()) <= 3 and len(t) <= 25 and bool(re.search(r"[a-z]", t)) and bool(re.search(r"\d", t))
            and not re.search(r"\b(r\$|reais|real|kg|dia|dias|hora|horas|h)\b", t))


SEGUE_PEDIDO = timedelta(minutes=30)   # mensagem nova até 30 min depois de uma busca pode ser detalhe dela


def _agradeceu(texto):
    """'obrigado', 'valeu', 'sim', 'era isso', 'gostei', 'entendi', emoji de joinha/coração."""
    import re
    t = _norm(texto)
    return bool(re.search(r"\b(obrigad[oa]|obg|brigad[oa]|valeu|vlw|sim|s|era isso|isso mesmo|gostei|amei|perfeito|"
                          r"show|top|otimo|beleza|blz|ok|entendi|certo|massa)\b", t)) or (
        not re.search(r"[a-z0-9]", t) and bool(texto.strip()))   # só emoji (👍❤️)


def _sim(texto):
    """'sim', 'quero', 'pode', 'manda', 'claro', 'bora', 'ok' → aceitou ver outros vendedores."""
    import re
    return bool(re.search(r"\b(sim|s|ss|quero|pode|manda|mostra|claro|bora|ok|okay|isso|yes|por favor|pfv)\b", _norm(texto)))


def _nao(texto):
    import re
    return bool(re.search(r"\b(nao|n|nem|dispenso)\b", _norm(texto)))


def _responder_outros(api, ig_id, autor, feitos, agora, aceitou):
    """Resposta ao "quer que eu mostre de outros vendedores?". Devolve (ids, status, termo, ofertas)."""
    enviar = lambda txt: api._req("POST", f"{ig_id}/messages", json={"recipient": {"id": autor}, "message": {"text": txt}})
    limite = (agora - JANELA_DM).strftime(_fmt())
    regs = [v for v in feitos.values() if v.get("autor") == autor and v.get("oferta_outros") and v.get("termo")
            and v.get("em", "") >= limite]
    if not aceitou or not regs:
        r = enviar(DM_OUTROS_NAO if not aceitou else DM_OBRIGADO)
        return [(r or {}).get("message_id")], "recusou_outros" if not aceitou else "sem_pedido", "", []
    pedido = max(regs, key=lambda v: v["em"])
    pedido["oferta_outros"] = False   # oferece uma vez só
    t, teto, lojas = pedido["termo"], pedido.get("preco_max", 0), pedido.get("lojas")
    ofs = achados(t, lojas=lojas, preco_max=teto, livre=True)
    if not ofs:
        r = enviar(DM_OUTROS_NADA.format(t=_com_teto(t, teto)))
        return [(r or {}).get("message_id")], "outros_nao_achou", t, []
    ids = [(enviar(DM_OUTROS) or {}).get("message_id")]
    ids.append((enviar_dm(api, ig_id, None, _com_teto(t, teto), ofs, destinatario=autor, lojas=lojas) or {}).get("message_id"))
    return ids, "outros_vendedores", t, ofs


def _negou(texto):
    """'não', 'não era', 'errado' (sem dizer o que quer) → pede mais detalhe."""
    import re
    return bool(re.search(r"\b(nao|n|errad[oa]|nada a ver|outr[oa])\b", _norm(texto)))


def _pedido_recente(feitos, autor, agora, janela=None):
    """O último termo que essa pessoa buscou no direct, se foi há pouco ("" se não tem)."""
    limite = (agora - (janela or SEGUE_PEDIDO)).strftime(_fmt())
    regs = [v for v in feitos.values() if v.get("autor") == autor and v.get("termo") and v.get("em", "") >= limite
            and v.get("status") in ("entregue", "nao_achou")]
    return max(regs, key=lambda v: v["em"])["termo"] if regs else ""


def _teto_recente(feitos, autor, agora, janela=None):
    """O teto de preço do último pedido dessa pessoa ("abaixo de 350" vale também para o detalhe seguinte)."""
    limite = (agora - (janela or SEGUE_PEDIDO)).strftime(_fmt())
    regs = [v for v in feitos.values() if v.get("autor") == autor and v.get("termo") and v.get("em", "") >= limite]
    return max(regs, key=lambda v: v["em"]).get("preco_max", 0) if regs else 0


def _lojas_recentes(feitos, autor, agora, janela=None):
    """A loja que a pessoa pediu no último pedido ("no mercado livre" vale também para o detalhe seguinte)."""
    limite = (agora - (janela or SEGUE_PEDIDO)).strftime(_fmt())
    regs = [v for v in feitos.values() if v.get("autor") == autor and v.get("termo") and v.get("em", "") >= limite]
    return max(regs, key=lambda v: v["em"]).get("lojas") if regs else None


def _so_detalhe(texto):
    """Mensagem que só detalha a busca (cor, preço, marca, tamanho), sem pedir link de um achado."""
    import re
    n = _norm(texto)
    return bool(preco_teto(texto) or _voltagem(texto) or re.search(
        r"\b(ou|cor|preto|preta|branco|branca|azul|rosa|vermelho|cinza|marca|marcas|tamanho|modelo|maior|menor|"
        r"barato|mais barato|voltagem|volts?|versao|adulto|adulta|infantil|masculino|feminino)\b", n))


def _manter_ou(texto, t):
    """A IA às vezes junta "mondial ou wap" em "aspirador mondial wap" (ninguém vende os dois juntos):
    volta o "ou" para virar duas buscas."""
    import re
    if not t or " ou " in t:
        return t
    for a, b in re.findall(r"(\w+) ou (\w+)", _norm(texto)):
        ps = t.split()
        na = [i for i, p in enumerate(ps) if _norm(p) == a]
        nb = [i for i, p in enumerate(ps) if _norm(p) == b]
        if na and nb and nb[0] == na[0] + 1:
            ps[na[0]] = f"{ps[na[0]]} ou"
            return " ".join(ps)
    return t


def _sem_teto(t):
    """'robô aspirador mondial ou wap abaixo de 350' → ('robô aspirador mondial ou wap', 350) (envio manual/teste)."""
    import re
    teto = preco_teto(t)
    if teto:
        t = re.split(r"\s+(?:com\s+)?(?:pre[cç]o\s+)?(?:abaixo|menos|at[eé]|m[aá]x\w*|no m[aá]ximo)\b", t, maxsplit=1)[0]
    return t.strip(" ,."), teto


def _com_teto(t, teto):
    return f"{t} até R$ {teto:,.0f}".replace(",", ".") if teto else t


def _mesmo_pedido(t, titulo):
    """O pedido é do próprio produto do Reels? ('onde compra esse fone' no Reels de um fone → sim)."""
    nome = _palavras(titulo)
    pedido = [p for p in _palavras(t) if len(p) > 2 and p not in VAZIAS]
    return bool(pedido) and any(n.startswith(p) or p.startswith(n) for p in pedido for n in nome if len(n) > 2)


def tomados():
    """Comentários de Reels de oferta que a Busca do Zé já atendeu (o responder não manda o link deles)."""
    return {k for k, v in carregar().get("comentarios", {}).items()
            if v.get("reels_oferta") and v.get("status") not in ("link", "ignorado")}


def rodar(api, minha, ja_respondidos=None):
    """Atende os comentários novos do post fixo. Devolve quantas buscas entregou."""
    if config.PERFIL not in ("garimpo", "ana"):
        return 0
    d = carregar()
    ig_id = minha["user_id"]
    coms = []
    from .responder import numero_pedido, pediu_link, posts_top, so_pediu_link
    tops = posts_top()   # carrosséis do Top 5: comentário com pedido de produto vira busca;
    for post in tops:    # "QUERO 3"/"QUERO" fica com o responder (link do produto do carrossel)
        try:
            coms += [dict(c, _top=len(tops[post].get("itens") or [])) for c in api.comentarios(post)]
        except Exception as e:
            print(f"⚠️  Busca do Zé: comentários do Top {post}: {e}")
    for post in posts_da_busca(api, ig_id, d):
        falhas = d.setdefault("falhas", {})
        try:
            coms += api.comentarios(post)
            falhas.pop(post, None)
        except Exception as e:   # post apagado (ex.: Reels antigo do rodízio): sai da lista após 3 erros seguidos
            falhas[post] = falhas.get(post, 0) + 1
            print(f"::warning::Busca do Zé: post {post} indisponível ({str(e)[:300]}) — tentativa {falhas[post]}/3.")
            if falhas[post] >= 3:
                d["ids"].remove(post)
                falhas.pop(post)
                d.setdefault("removidos", []).append(post)   # não volta pelo registro dos Reels
    # Reels de oferta: a Busca do Zé vale em todos
    try:
        from .garimpar import carregar_fila
        from .responder import posts_ativos
        for o in posts_ativos(carregar_fila()):
            if o.get("formato") != "reels" or o["id_post"] in d["ids"]:
                continue
            try:
                coms += [dict(c, _oferta=o.get("titulo") or o.get("nome", "")) for c in api.comentarios(o["id_post"])]
            except Exception as e:
                print(f"⚠️  Busca do Zé: comentários do Reels {o['id_post']}: {e}")
    except Exception as e:
        print(f"⚠️  Busca do Zé: não consegui ler os Reels de oferta ({e})")
    feitos = 0
    for c in coms:
        cid, autor = c["id"], (c.get("from") or {}).get("id")
        if cid in d["comentarios"] or autor == ig_id or c.get("username") == minha.get("username"):
            continue
        if feitos >= MAX_POR_RODADA:
            break
        usuario = c.get("username") or (c.get("from") or {}).get("username", "")
        texto = c.get("text", "")
        if c.get("_top") and (numero_pedido(texto, c["_top"]) or so_pediu_link(texto)):
            continue   # pediu link de um produto do Top: quem responde é o responder
        reg = {"usuario": usuario, "autor": autor, "texto": texto, "em": _agora().strftime(_fmt())}
        if "_oferta" in c:   # Reels de oferta: só vira busca se pedir OUTRO produto
            if so_pediu_link(texto):
                continue   # "quero", "link", "preço?" → responder manda o link da oferta
            from .pedidos import _termo
            t = _termo(texto)   # aqui só conta pedido de produto de verdade (elogio/pergunta ficam de fora)
            reg.update({"termo": t, "reels_oferta": True})
            if not t or _mesmo_pedido(t, c["_oferta"]):
                reg["status"] = "link" if pediu_link(texto) else "ignorado"   # é sobre o próprio produto
                d["comentarios"][cid] = reg
                continue
        else:
            t = termo(texto)
        reg["termo"] = t
        if not t:
            reg["status"] = "ignorado"   # elogio, emoji, marcação de amigo...
            d["comentarios"][cid] = reg
            continue
        try:
            ofs = achados(t)
        except Exception as e:
            print(f"⚠️  Busca do Zé '{t}' falhou: {e}")
            continue   # não registra: tenta de novo na próxima rodada
        try:
            if ofs:
                enviar_dm(api, ig_id, cid, t, ofs)
                api.responder_comentario(cid, PUBLICAS[len(d["comentarios"]) % len(PUBLICAS)].format(u=usuario))
                reg.update({"status": "entregue", "achados": [o["id"] for o in ofs], **_resumo(ofs)})
                print(f"🔎 @{cofre.oculto(usuario)} buscou '{t}' → {len(ofs)} achados no direct.")
            else:
                api.responder_comentario(cid, PUBLICA_NADA.format(u=usuario, t=t))
                reg["status"] = "nao_achou"
                print(f"🔎 @{cofre.oculto(usuario)} buscou '{t}' → nada bom o bastante.")
            feitos += 1
        except Exception as e:
            reg["status"] = f"erro: {str(e)[:200]}"
            print(f"::warning::Busca do Zé: não consegui responder @{cofre.oculto(usuario)}: {e}")
        d["comentarios"][cid] = reg
    salvar(d)
    return feitos


def _testar_fotos(o):
    """Diagnóstico (19/11/2026, Arno sem foto no cartão): quais fotos abrem de fora e qual vai no cartão."""
    for u in dict.fromkeys([o.get("imagem"), *(o.get("imagens_feed") or {}).values()]):
        if u:
            print(f"    foto {'ok' if _abre(u) else 'NÃO ABRE'}: {u}")
    print(f"    página: {o.get('pagina')}")
    print(f"    → no cartão: {_foto_cartao(o)}")


if __name__ == "__main__":   # teste: python -m src.busca_ze "celular" "fone bluetooth"
    import sys
    if sys.argv[1:2] == ["conversas"]:   # diagnóstico: o que o robô enxerga no direct
        from . import instagram
        ig = instagram.conferir_conta()["user_id"]
        for c in _conversas(instagram, ig)[:8]:
            ms = (c.get("messages") or {}).get("data") or []
            u = ms[0] if ms else {}
            quem = "PÁGINA" if (u.get("from") or {}).get("id") == ig else "pessoa"
            print(f"::notice::{c.get('updated_time')} | última de {quem}: {(u.get('message') or '[sem texto]')[:25]!r} "
                  f"({u.get('created_time')})")
        sys.exit(0)
    if sys.argv[1:2] == ["posts"]:   # diagnóstico: posts do perfil e quantos comentários a API lê de cada
        from . import instagram
        ig = instagram.conferir_conta()["user_id"]
        corpo = instagram._req("GET", f"{ig}/media", params={
            "fields": "id,media_type,media_product_type,timestamp,caption,comments_count,permalink", "limit": 15})
        for m in corpo.get("data", []):
            try:
                n = len(instagram.comentarios(m["id"]))
            except Exception as e:
                n = f"erro {str(e)[:80]}"
            print(f"::notice::{m['id']} {m.get('media_product_type')} {m.get('timestamp')} "
                  f"coments={m.get('comments_count')}/{n} {m.get('permalink')} | {(m.get('caption') or '')[:50]!r}")
        sys.exit(0)
    if sys.argv[1:2] == ["revisar"]:   # buscas dos últimos N dias (padrão 7), com o que foi mandado
        dias = int(sys.argv[2]) if len(sys.argv) > 2 else 7
        lim = (_agora() - timedelta(days=dias)).strftime(_fmt())
        d = carregar()
        regs = [dict(v, onde="direct") for v in d.get("dms", {}).values()] + \
               [dict(v, onde="comentário") for v in d.get("comentarios", {}).values()]
        for v in sorted((v for v in regs if v.get("em", "") >= lim and v.get("termo")), key=lambda v: v["em"]):
            print(f"\n{v['em']} @{cofre.oculto(v.get('usuario'))} ({v['onde']}): {v.get('texto', '')[:80]!r} → "
                  f"\"{v['termo']}\" [{v.get('status')}, IA: {v.get('ia', '?')}]")
            for e in v.get("enviados", []):
                print(f"   • {e}")
        sys.exit(0)
    if sys.argv[1:2] == ["enviar"]:   # python -m src.busca_ze enviar <@ de quem buscou no direct> <termo> [intro]
        from . import instagram
        usuario, t = sys.argv[2].lstrip("@").lower(), sys.argv[3].strip()
        intro = (sys.argv[4] if len(sys.argv) > 4 else "").strip()
        ig = instagram.conferir_conta()["user_id"]
        d = carregar()
        regs = [v for v in d.get("dms", {}).values() if (v.get("usuario") or "").lower() == usuario]
        if not regs:
            sys.exit(f"::error::Não achei busca de @{cofre.oculto(usuario)} no direct. Nada foi enviado.")
        autor = max(regs, key=lambda v: v["em"])["autor"]
        if t.lower().startswith("ml:") and not _ml.ativo():
            raise SystemExit("🛑 Mercado Livre desligado em 18/12/2026: o robô não manda mais link do ML.")
        if t.lower().startswith("ml:"):   # 26/11/2026 (Herica): cartões do catálogo do ML sem preço (API não dá)
            from . import mercadolivre
            cards = []
            for i, item in enumerate([x.strip() for x in t[3:].split(";") if x.strip()][:ACHADOS], 1):
                pid, _, preco = (p.strip() for p in item.partition("|"))   # 27/11/2026: "ml: URL | 40,90"
                if pid.lower().startswith("http"):   # link de afiliado pronto (meli.la do painel): botão usa ele
                    from . import link_ze
                    o = (link_ze._mercadolivre(pid) or {}).get("oferta") or {}
                    pr = {"name": o.get("nome", ""), "pictures": [{"url": o["imagem"]}] if o.get("imagem") else []}
                    link = pid
                    print(f"::notice::Link {pid} → {o.get('id')} | {o.get('link_afiliado')}")
                else:
                    pid = pid.upper()
                    pr = mercadolivre._get(f"/products/{pid}").json()
                    link = mercadolivre.link_afiliado(f"https://www.mercadolivre.com.br/p/{pid}")
                fotos = [f.get("url") for f in pr.get("pictures") or [] if f.get("url")]
                cards.append({"title": f"{i}. {_curto(pr.get('name', '') or 'Achado do Mercado Livre', 70)}",
                              "subtitle": f"Mercado Livre • {'R$ ' + preco if preco else 'preço do dia na página'} • link de afiliado",
                              "image_url": fotos[0] if fotos else None, "default_action": {"type": "web_url", "url": link},
                              "buttons": [{"type": "web_url", "url": link, "title": f"🛒 Ver achado {i}"}]})
                print(f"::notice::Cartão {i}: {pr.get('name')} | foto={'sim' if fotos else 'NÃO'}")
            robo = d.setdefault("msgs_robo", [])
            rs = []
            if intro:
                rs.append(instagram._req("POST", f"{ig}/messages", json={"recipient": {"id": autor}, "message": {"text": intro}}))
            rs.append(instagram._req("POST", f"{ig}/messages", json={"recipient": {"id": autor}, "message": {
                "attachment": {"type": "template", "payload": {"template_type": "generic", "elements": cards}}}}))
            robo += [r["message_id"] for r in rs if (r or {}).get("message_id")]
            salvar(d)
            print(f"::notice::Enviados {len(cards)} cartões do Mercado Livre a @{cofre.oculto(usuario)}.")
            sys.exit(0)
        if t.lower().startswith("escolher:"):
            ofs, teto = escolhidos(t), 0
            t = _com_teto(*_sem_teto(t.split(":", 1)[1].split(";")[0].split("::")[0].strip()))
            lojas = None
        else:
            lojas = [loja_pedida(t)] if loja_pedida(t) else None   # "iphone 17 no mercado livre" (26/11/2026)
            t, teto = _sem_teto(_sem_loja(t) if (lojas or pediu_ml_desligado(t)) else t)
            ofs = achados(t, lojas=lojas, preco_max=teto)
        if not ofs:
            sys.exit(f"::error::Nada bom para '{t}'. Nada foi enviado.")
        # 7/11/2026 (Bruno): as mensagens do envio manual contam como do robô, senão o robô achava
        # que era o Fred conversando e ficava 2h sem responder a pessoa
        robo = d.setdefault("msgs_robo", [])
        rs = []
        if intro:
            rs.append(instagram._req("POST", f"{ig}/messages", json={"recipient": {"id": autor}, "message": {"text": intro}}))
        rs.append(enviar_dm(instagram, ig, None, _com_teto(t, teto), ofs, destinatario=autor, lojas=lojas))
        rs.append(instagram._req("POST", f"{ig}/messages", json={"recipient": {"id": autor}, "message": {"text": DM_CONFERE}}))
        robo += [r["message_id"] for r in rs if (r or {}).get("message_id")]
        for o in ofs:
            print(f"::notice::Enviado a @{cofre.oculto(usuario)}: {_nome_loja(o)} R$ {o['preco_fmt']} {_selo(o, True)} — {o['nome'][:80]}")
        d["dms"][f"manual-{_agora().strftime('%Y%m%d%H%M%S')}"] = {
            "autor": autor, "usuario": usuario, "texto": "(envio manual)", "termo": t, "em": _agora().strftime(_fmt()),
            "status": "entregue", "achados": [o["id"] for o in ofs], **_resumo(ofs), **({"preco_max": teto} if teto else {}),
            **({"lojas": lojas} if lojas else {})}
        salvar(d)
        sys.exit(0)
    if sys.argv[1:2] == ["atalhos"]:   # python -m src.busca_ze atalhos → grava as perguntas do direct
        try:
            from . import instagram
            configurar_atalhos(instagram)
        except Exception as e:
            print(f"::error::{str(e)[:500]}")
            sys.exit(1)
        sys.exit(0)
    for t in sys.argv[1:] or ["celular"]:
        t = t.strip()
        livre = t.lower().startswith("outros:")   # prévia do "outros vendedores" (sem garantia de qualidade)
        if livre:
            busca, teto = _sem_teto(t.split(":", 1)[1].strip())
            print(f"\n🔎 outros vendedores: \"{_com_teto(busca, teto)}\"")
            for o in achados(busca, preco_max=teto, livre=True):
                print(f"  • {_nome_loja(o):<14} R$ {o['preco_fmt']:>9} {_selo(o, True):<28} — {o['nome'][:80]}")
            continue
        if t.lower().startswith("escolher:"):   # prévia do envio de produtos escolhidos
            print(f"\n🔎 {t}")
            for o in escolhidos(t):
                print(f"  • {_nome_loja(o):<14} R$ {o['preco_fmt']:>9} {_selo(o, True):<28} — {o['nome'][:80]} [{o['id']}]")
                _testar_fotos(o)
            continue
        ant, _, t = t.rpartition(">")   # "roupa de motocross > consegue de adulto?" = conversa com 2 mensagens
        ant = (termo(ant.strip()) or ant.strip()) if ant else ""
        loja = loja_pedida(t)   # "iphone 17 > procura no mercado livre" (26/11/2026)
        lojas = [loja] if loja else None
        sem_ml = not loja and pediu_ml_desligado(t)
        if sem_ml:
            print(f"🛑 Pediu Mercado Livre (desligado): o Zé avisa e busca nas outras lojas → {AVISO_SEM_ML.format(onde=_onde())}")
        busca, teto = _sem_teto(_sem_loja(t) if (loja or sem_ml) else t)
        if (loja or sem_ml) and ant and not (termo(busca, ant) if busca else ""):
            busca = ant
        if " ou " not in busca:   # igual ao direct: detalhe sem produto ("preciso em 220 v") continua a busca anterior
            novo = termo(busca, ant)
            if not novo and ant and _so_detalhe(busca):
                novo = _junta_pedido(ant, busca, "")
            busca = _manter_ou(t, novo or busca)
        print(f"\n🔎 {t.strip()}" + (f"  (antes: {ant})" if ant else "") + f"  → busca \"{_com_teto(busca, teto)}\""
              + (f" só {_onde(lojas)}" if lojas else ""))
        try:
            for o in achados(busca, lojas=lojas, preco_max=teto):
                print(f"  • {_nome_loja(o):<14} R$ {o['preco_fmt']:>9} {_selo(o, True):<28} — {o['nome'][:80]}")
        except Exception as e:
            print(f"  ⚠️  {e}")
