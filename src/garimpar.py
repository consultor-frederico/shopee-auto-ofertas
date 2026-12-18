"""Etapa 1 — Garimpo: busca ofertas no nicho, filtra, gera a legenda e põe na fila.

Uso: python -m src.garimpar
"""
import json
import random
import sys
from datetime import datetime, timedelta, timezone

from . import aliexpress, awin, busca_profunda, camadas, config, curadoria, historico_precos, legenda, marcas, mercadolivre, shopee, variedade

BRT = timezone(timedelta(hours=-3))
FMT = "%Y-%m-%d %H:%M:%S"


def agora():
    return datetime.now(BRT)


def carregar_fila():
    if config.ARQ_FILA.exists():
        fila = json.loads(config.ARQ_FILA.read_text(encoding="utf-8"))
        # 18/12/2026: Mercado Livre desligado (regra do programa de afiliados) → as do ML que esperavam vez saem
        n = mercadolivre.retirar_da_fila(fila)
        if n:
            print(f"🛑 Mercado Livre desligado: {n} oferta(s) do ML saíram da fila.")
        return fila
    return {"ofertas": {}}


def salvar_fila(fila):
    config.ARQ_FILA.parent.mkdir(parents=True, exist_ok=True)
    config.ARQ_FILA.write_text(json.dumps(fila, ensure_ascii=False, indent=2), encoding="utf-8")


def _num(v, padrao=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return padrao


def normalizar(no, categoria, palavra):
    preco = _num(no.get("priceMin"))
    desconto = int(_num(no.get("priceDiscountRate")))
    if 0 < desconto < 1:          # caso a API devolva fração (0.3) em vez de inteiro (30)
        desconto = int(desconto * 100)
    preco_de = round(preco / (1 - desconto / 100), 2) if 5 <= desconto < 90 else None
    from .precos import ajustar_de
    return ajustar_de({
        "id": str(no["itemId"]),
        "nome": (no.get("productName") or "").strip(),
        "categoria": categoria,
        "palavra": palavra,
        "preco": preco,
        "preco_fmt": f"{preco:,.2f}".replace(",", "X").replace(".", ",").replace("X", "."),
        "preco_de": preco_de,
        "desconto": desconto if preco_de else 0,
        "comissao": round(_num(no.get("commission")), 2),
        "comissao_pct": round(_num(no.get("commissionRate")) * 100, 1),
        "vendas": int(_num(no.get("sales"))),
        "nota": round(_num(no.get("ratingStar")), 1),
        "loja": no.get("shopName") or "",
        "loja_id": no.get("shopId"),
        "cat_ids": no.get("productCatIds") or [],
        "plataforma": "shopee",
        "imagem": no.get("imageUrl") or "",
        "link_afiliado": no.get("offerLink") or "",
        "preco_max": _num(no.get("priceMax")) or None,
        "internacional": shopee.eh_internacional(no.get("productLink")) is True,
        "pagina_busca": no.get("_pagina"),
    })


def _pct_min(o, nivel_cfg):
    """A AliExpress paga 7% padrão no Brasil: lá o mínimo em % é o da config.COMISSAO_PCT_ALIEXPRESS
    (o mínimo em R$ continua igual, então só passa produto que paga bem de verdade)."""
    if o.get("plataforma") == "aliexpress":
        return min(nivel_cfg["comissao_pct"], config.COMISSAO_PCT_ALIEXPRESS)
    return nivel_cfg["comissao_pct"]


def candidato_achado(o):
    """Poucas vendas (abaixo do Prata) e nota alta: pode virar 💎 Achado escondido se o uau for alto."""
    a = config.NIVEL_ACHADO
    return a["vendas_min"] <= o["vendas"] < config.NIVEIS["prata"]["vendas"] and o["nota"] >= a["nota"]


def motivo_recusa(o):
    """Corte duro: o mínimo para entrar na fila (Prata, ou possível 💎 Achado com regras próprias)."""
    prata = config.NIVEIS["prata"]
    nome = o["nome"].lower()
    if not o["link_afiliado"] or not o["imagem"]:
        return "sem link ou imagem"
    if o["nota"] < config.NOTA_MINIMA:
        return "nota baixa"
    achado = candidato_achado(o)
    if o["vendas"] < prata["vendas"] and not achado:
        return "poucas vendas"
    minimo = config.NIVEL_ACHADO if achado else prata   # achado: comissão a partir de R$ 3
    if o["comissao"] < minimo["comissao_rs"] or o["comissao_pct"] < _pct_min(o, minimo):
        return "comissão baixa"
    if o["preco"] <= 0 or o["preco"] > config.PRECO_MAXIMO:
        return "preço fora da faixa"
    if any(p in nome for p in config.PALAVRAS_PROIBIDAS):
        return "palavra proibida"
    return None


def nivel(o):
    """'ouro', 'prata', 'achado' (💎 escondido) ou None, combinando números e fator uau."""
    for nome in ("ouro", "prata"):
        n = config.NIVEIS[nome]
        if (o["vendas"] >= n["vendas"] and o["comissao"] >= n["comissao_rs"]
                and o["comissao_pct"] >= _pct_min(o, n) and o.get("uau", 0) >= n["uau"]):
            return nome
    a = config.NIVEL_ACHADO
    if (candidato_achado(o) and o.get("uau", 0) >= a["uau"]
            and o["comissao"] >= a["comissao_rs"] and o["comissao_pct"] >= _pct_min(o, a)):
        return "achado"
    # 🏷️ conhecido (src/camadas.py): marca famosa / campeão de vendas com os números do Prata, uau a partir de 5
    p = config.NIVEIS["prata"]
    if (camadas.conhecido(o) and o["vendas"] >= p["vendas"] and o["comissao"] >= p["comissao_rs"]
            and o["comissao_pct"] >= _pct_min(o, p)):
        return "prata"
    return None


BONUS_NIVEL = {"ouro": 15, "achado": 18, "prata": 0}
SELO = {"ouro": "🏅", "achado": "💎", "prata": "🥈"}


def pontuar(o):
    """Prioriza o que é diferente (uau), o que paga (comissão) e o que converte (vendas, nota)."""
    return round(o.get("uau", 5) * config.PESO_UAU + min(o["comissao"], 60) * 1.2 + min(o["vendas"], 20000) / 800
                 + (o["nota"] - 4.5) * 10 + o["desconto"] / 10, 2)


def _dias(reg):
    return (agora() - datetime.strptime(reg["criado_em"], FMT).replace(tzinfo=BRT)).days


def ja_usado(fila, item_id):
    """True = bloqueado. Entre 14 e 30 dias, o produto pode voltar só para o Telegram."""
    reg = fila["ofertas"].get(item_id)
    if not reg:
        return False
    return _dias(reg) < config.DIAS_SEM_REPETIR_TELEGRAM


def so_telegram(fila, item_id):
    reg = fila["ofertas"].get(item_id)
    return bool(reg) and _dias(reg) < config.DIAS_SEM_REPETIR


def limpar_fila(fila):
    """Vence pendentes antigos e esquece registros além do prazo de não repetição."""
    limite_pend = agora() - timedelta(days=config.DIAS_VALIDADE_PENDENTE)
    limite_hist = agora() - timedelta(days=config.DIAS_SEM_REPETIR + 5)
    for item_id, reg in list(fila["ofertas"].items()):
        criado = datetime.strptime(reg["criado_em"], FMT).replace(tzinfo=BRT)
        if criado < limite_hist:
            del fila["ofertas"][item_id]
        elif reg["status"] == "pendente" and criado < limite_pend:
            reg["status"] = "vencido"
    # mesma loja: fica só o melhor (até MAX_POR_LOJA_NA_FILA); pedidos de seguidores não contam
    por_loja = {}
    for reg in fila["ofertas"].values():
        if reg["status"] == "pendente" and reg.get("loja") and not reg.get("pedido") and not reg.get("video_manual"):
            por_loja.setdefault(reg["loja"], []).append(reg)
    cortados = 0
    for loja, regs in por_loja.items():
        for reg in sorted(regs, key=lambda r: r.get("pontos", 0), reverse=True)[config.MAX_POR_LOJA_NA_FILA:]:
            reg["status"] = "vencido"
            cortados += 1
    if cortados:
        print(f"✂️  {cortados} ofertas saíram da fila (mais de {config.MAX_POR_LOJA_NA_FILA} da mesma loja).")


def _buscar_paginas(buscar, alvo, paginas):
    """Busca várias páginas/ordens; para de descer quando a página vem incompleta.
    Cada item de 'paginas' é (página, ordem) ou (página, ordem, "ams")."""
    nos, falhou, esgotou = [], 0, set()
    for pagina, ordem, *extra in paginas:
        ams = "ams" in extra
        chave = (ordem, ams)
        if chave in esgotou:
            continue
        try:
            r = buscar(alvo, pagina=pagina, ordem=ordem, ams=True) if ams else buscar(alvo, pagina=pagina, ordem=ordem)
        except TypeError:
            if ams:
                continue
            return buscar(alvo), False
        except Exception as e:
            falhou += 1
            print(f"❌ Busca '{alvo}' (pág. {pagina}, ordem {ordem}{', ams' if ams else ''}): {e}")
            continue
        if ordem == 2 and not ams:   # mais vendidos: guarda a página, para medir se descer mais fundo rende
            for no in r:
                no.setdefault("_pagina", pagina)
        nos += r
        if len(r) < 50:
            esgotou.add(chave)
    return nos, falhou == len(paginas)


_IDS_ANA = None


def ids_da_ana():
    """Produtos que a OUTRA conta já pegou (30 dias), para as contas não parecerem ligadas.
    08/11/2026 (Fred): o Garimpo é a prioridade e a Ana é a segunda opção. Então:
    - Garimpo: só pula o que a Ana já POSTOU (o que está só na fila dela, o Garimpo pode pegar);
    - Ana: pula tudo o que o Garimpo postou ou tem na fila. Lido 1x por rodada."""
    global _IDS_ANA
    if _IDS_ANA is None:
        _IDS_ANA = set()
        outra = {"garimpo": "ana", "ana": "garimpo"}.get(config.PERFIL)
        arq = config.PERFIS[outra]["pasta_dados"] / "fila.json" if outra else None
        if arq and arq.exists():
            try:
                ofertas = json.loads(arq.read_text(encoding="utf-8")).get("ofertas", {})
                _IDS_ANA = {i for i, r in ofertas.items() if r.get("criado_em") and _dias(r) < config.DIAS_SEM_REPETIR
                            and (config.PERFIL == "ana" or r.get("postado_em"))}
            except (OSError, ValueError, KeyError):
                pass
    return _IDS_ANA


def _filtrar(fila, ofertas, origem, candidatos, recusas):
    for o in ofertas:
        if o["id"] in candidatos or ja_usado(fila, o["id"]):
            continue
        if o["id"] in ids_da_ana():
            k = "já está no Garimpo" if config.PERFIL == "ana" else "já está na Ana"
            recusas[k] = recusas.get(k, 0) + 1
            continue
        m = motivo_recusa(o) or (aliexpress.recusa_extra(o) if o["plataforma"] == "aliexpress" else None)
        if m:
            recusas[m] = recusas.get(m, 0) + 1
            continue
        o["so_telegram"] = so_telegram(fila, o["id"])
        o["origem_busca"] = origem
        candidatos[o["id"]] = o


def _por_categoria_aprendida(mem, nos, rotulo):
    """Produtos de loja/categoria não têm palavra: o nicho vem das categorias que o robô aprendeu."""
    ofertas = []
    for no in nos:
        cat = busca_profunda.categoria_de(mem, no.get("productCatIds"))
        if cat:
            ofertas.append(normalizar(no, cat, rotulo))
    return ofertas


TERMOS_LOJA = ["utilidades", "variedades", "importados", "store", "shop", "casa", "pet", "tech",
               "eletronicos", "auto", "brinquedos", "kids", "achados", "presentes", "gadgets", "magazine"]


def coletar_extras(fila, mem, candidatos, recusas):
    """Garimpo além das palavras: lojas que já deram achado, lojas de comissão alta e categorias."""
    lojas = busca_profunda.lojas_para_garimpar(mem, config.LOJAS_POR_GARIMPO)
    # completa com lojas de comissão alta da Shopee (a busca de lojas procura no NOME da loja)
    for termo in random.sample(TERMOS_LOJA, 3):
        if len(lojas) >= config.LOJAS_POR_GARIMPO:
            break
        try:
            achadas = shopee.buscar_lojas(termo, limite=20)
        except Exception as e:
            print(f"⚠️  Lojas de comissão alta ('{termo}'): {e}")
            continue
        boas = [l for l in achadas if float(l.get("commissionRate") or 0) >= 0.15
                and float(l.get("ratingStar") or 0) >= 4.7 and str(l["shopId"]) not in dict(lojas)]
        print(f"🔍 Lojas '{termo}': {len(achadas)} encontradas, {len(boas)} com comissão ≥ 15% e nota ≥ 4,7")
        for l in random.sample(boas, len(boas)):
            if len(lojas) >= config.LOJAS_POR_GARIMPO:
                break
            lojas.append((str(l["shopId"]), l.get("shopName", "")))
    for shop_id, nome in lojas:
        nos = []
        for pagina in range(1, config.PAGINAS_LOJA + 1):
            try:
                r = shopee.buscar_loja(shop_id, pagina=pagina)
            except Exception as e:
                print(f"❌ Loja {nome or shop_id}: {e}")
                break
            nos += r
            if len(r) < 50:
                break
        busca_profunda.marcar_uso(mem, "lojas", shop_id)
        mem["lojas"][str(shop_id)].setdefault("nome", nome)
        ofertas = _por_categoria_aprendida(mem, nos, f"loja {nome or shop_id}")
        print(f"🏪 Loja '{nome or shop_id}': {len(nos)} produtos ({len(ofertas)} do nosso nicho)")
        _filtrar(fila, ofertas, "loja", candidatos, recusas)
    # Lista "em alta" da própria Shopee: os mais vendidos com comissão, várias páginas
    em_alta = []
    for pagina in range(1, config.PAGINAS_EM_ALTA + 1):
        try:
            r = shopee.buscar_em_alta(pagina=pagina)
        except Exception as e:
            print(f"❌ Em alta (pág. {pagina}): {e}")
            break
        em_alta += r
        if len(r) < 50:
            break
    ofertas = _por_categoria_aprendida(mem, em_alta, "em alta shopee")
    print(f"🔥 Em alta na Shopee: {len(em_alta)} produtos ({len(ofertas)} do nosso nicho)")
    _filtrar(fila, ofertas, "em_alta", candidatos, recusas)
    for cat_id, nicho in busca_profunda.categorias_para_garimpar(mem, config.CATEGORIAS_POR_GARIMPO):
        nos, _ = _buscar_paginas(lambda alvo, **kw: shopee.buscar_categoria(alvo, **kw), cat_id,
                                 config.PAGINAS_CATEGORIA)
        busca_profunda.marcar_uso(mem, "categorias", cat_id)
        ofertas = [normalizar(no, nicho, f"categoria {cat_id}") for no in nos]
        print(f"🗂️  Categoria {cat_id} ({nicho}): {len(nos)} produtos")
        _filtrar(fila, ofertas, "categoria", candidatos, recusas)


def coletar_candidatos(fila, buscar=shopee.buscar_ofertas, escolhidas=None, mem=None):
    mem = mem if mem is not None else busca_profunda.carregar()
    if escolhidas is None:
        escolhidas = busca_profunda.escolher_palavras(mem)
    candidatos, recusas, erros = {}, {}, 0
    for cat, palavra, origem in escolhidas:
        profunda = origem != "fixa"
        nos, falhou_tudo = _buscar_paginas(
            buscar, palavra, config.PAGINAS_PROFUNDAS if profunda else config.PAGINAS_FIXAS)
        if falhou_tudo:
            erros += 1
            continue
        print(f"🔎 '{palavra}' ({cat}{', ' + origem if profunda else ''}): {len(nos)} resultados")
        busca_profunda.aprender_categorias(mem, nos, cat)
        ofertas = [normalizar(no, cat, palavra) for no in nos]
        n_hist = historico_precos.registrar(ofertas, fila)   # 📈 1 preço por dia (Tatu Carão da Black)
        if n_hist:
            print(f"   📈 {n_hist} preços no histórico")
        if aliexpress.configurado():
            ae = []
            buscas_ae = [("busca", 1)] + ([("alta", 1), ("busca", 2)] if profunda else [])
            for tipo, pag in buscas_ae:
                try:
                    metodo = aliexpress.METODO_EM_ALTA if tipo == "alta" else aliexpress.METODO_BUSCA
                    ae += aliexpress.buscar_produtos(palavra, pagina=pag, metodo=metodo)
                except Exception as e:
                    if "result is empty" not in str(e).lower():   # busca sem resultado não é erro
                        print(f"⚠️  AliExpress '{palavra}' ({tipo}, pág. {pag}): {e}")
            if ae:
                print(f"   🅰️ AliExpress: {len(ae)} resultados com entrega rápida")
            ofertas += [aliexpress.normalizar(p, cat, palavra) for p in ae]
        _filtrar(fila, ofertas, origem, candidatos, recusas)
    if escolhidas and erros == len(escolhidas):
        raise RuntimeError("Todas as buscas na Shopee falharam — verifique os segredos e a API.")
    # Lojas, "em alta" e categorias trazem de tudo: só no Garimpo VIP (público geral).
    # A Ana fica só nas palavras do nicho dela, para não aparecer brinquedo ou ferramenta.
    if buscar is shopee.buscar_ofertas and config.PERFIL == "garimpo":   # (nos testes com busca simulada, pula)
        try:
            coletar_extras(fila, mem, candidatos, recusas)
        except Exception as e:
            print(f"⚠️  Garimpo em lojas/categorias falhou ({e}) — seguindo com as palavras.")
    por_origem = {}
    for o in candidatos.values():
        por_origem[o["origem_busca"]] = por_origem.get(o["origem_busca"], 0) + 1
    print(f"📊 Passaram nos números: {len(candidatos)} {por_origem} | Recusados: {recusas}")
    return list(candidatos.values())


def _limite_familia(f):
    """Família nomeada em variedade.FAMILIAS (interruptor, umidificador, smartwatch…) é o mesmo produto
    para quem vê: só 1 esperando na fila. Família genérica (1ª palavra do nome) aceita config.MAX_PENDENTES_POR_FAMILIA."""
    return 1 if f in variedade.FAMILIAS else config.MAX_PENDENTES_POR_FAMILIA


def selecionar(candidatos, n, ja_na_fila=None, lojas_na_fila=None):
    """Pega os melhores, equilibrando as categorias e sem lotar a fila do mesmo tipo de produto."""
    fora = [o for o in candidatos if not variedade.diferenciado(o) and not camadas.conhecido(o)
            and o.get("nivel") in ("ouro", "achado")]
    for o in fora:
        print(f"   ↪️  {o['nivel']} fora da fila (uau {variedade.uau(o):.0f} abaixo de {config.UAU_MINIMO_POSTAR}): {o['nome'][:60]}")
    # só achado de verdade; com as camadas ligadas, também o 🏷️ conhecido (marca famosa, campeão de vendas)
    conhecidos = [o for o in candidatos if not variedade.diferenciado(o) and camadas.conhecido(o)]
    candidatos = [o for o in candidatos if variedade.diferenciado(o)]
    fams = dict(ja_na_fila or {})
    lojas = dict(lojas_na_fila or {})
    por_cat = {}
    for o in sorted(candidatos, key=lambda x: x["pontos"], reverse=True):
        por_cat.setdefault(o["categoria"], []).append(o)
    escolhidos, palavras, tipos, fams_rodada = [], set(), set(), set()
    # Repetição é inaceitável: na mesma rodada, no máximo 1 oferta por palavra-chave, por tipo
    # (ex.: "interruptor") e por família — e a família não pode lotar a fila (config.MAX_PENDENTES_POR_FAMILIA).
    # (Antes uma 2ª passada aceitava 2 do mesmo tipo e entraram dois interruptores iguais em 27/10/2026.)
    def rodada(restos, n):
        while len(escolhidos) < n and any(restos.values()):
            for cat in list(restos):
                while restos[cat] and len(escolhidos) < n:
                    o = restos[cat].pop(0)
                    t = tipo_produto(o["nome"])
                    f = variedade.familia(o)
                    motivo = ("mesma palavra" if o["palavra"] in palavras else
                              f"mesmo tipo ({t})" if t in tipos else
                              f"mesma família ({f})" if f in fams_rodada else
                              f"família {f} já tem {fams[f]} na fila" if fams.get(f, 0) >= _limite_familia(f) else
                              f"loja {o.get('loja')} cheia na fila" if o.get("loja") and lojas.get(o["loja"], 0) >= config.MAX_POR_LOJA_NA_FILA else
                              "parecido com outro da rodada" if any(curadoria.parecido(o["nome"], e["nome"], 0.35) for e in escolhidos) else "")
                    if motivo:
                        if o.get("nivel") in ("ouro", "achado"):
                            print(f"   ↪️  {o['nivel']} fora da fila ({motivo}): {o['nome'][:60]}")
                        continue
                    fams[f] = fams.get(f, 0) + 1
                    fams_rodada.add(f)
                    if o.get("loja"):
                        lojas[o["loja"]] = lojas.get(o["loja"], 0) + 1
                    escolhidos.append(o)
                    palavras.add(o["palavra"])
                    tipos.add(t)
                    break

    # 🗂️ dia temático (src/linhas.py): a linha do dia (ou de amanhã, na rodada da tarde) entra primeiro na fila
    from . import linhas
    tema = linhas.para_garimpo() if linhas.ligado() else []
    if tema:
        rodada({c: [o for o in v if linhas.de(o) in tema] for c, v in por_cat.items()}, min(n, linhas.NA_FILA_POR_GARIMPO))
        print(f"🗂️  Linha {', '.join(linhas.LINHAS[t]['nome'] for t in tema)}: {len(escolhidos)} na frente da fila")
    rodada({c: [o for o in v if o not in escolhidos] for c, v in por_cat.items()}, n)
    # 🏷️ conhecidos (src/camadas.py) entram depois dos especiais, no máximo CONHECIDOS_POR_GARIMPO por rodada
    if conhecidos:
        antes = len(escolhidos)
        por_cat = {}
        n_marca = 0
        for o in sorted(conhecidos, key=lambda x: x["pontos"], reverse=True):
            if marcas.eh_marca(o):   # loja oficial da Awin já tem vaga própria: no máximo 2 entre os conhecidos
                if n_marca >= 2:
                    continue
                n_marca += 1
            por_cat.setdefault(o["categoria"], []).append(o)
        if tema:
            rodada({c: [o for o in v if linhas.de(o) in tema] for c, v in por_cat.items()},
                   antes + min(camadas.CONHECIDOS_POR_GARIMPO, linhas.NA_FILA_POR_GARIMPO))
        rodada({c: [o for o in v if o not in escolhidos] for c, v in por_cat.items()}, antes + camadas.CONHECIDOS_POR_GARIMPO)
        for o in escolhidos[antes:]:
            o["camada"] = "conhecido"
            o["motivo_conhecido"] = camadas.motivo_conhecido(o)
        print(f"🏷️  Conhecidos: {len(escolhidos) - antes} entram na fila (de {len(conhecidos)} candidatos)")
    return escolhidos


_GENERICAS = {"mini", "super", "premium", "conjunto", "jogo", "par", "oferta", "moderno", "moderna", "pares", "peças", "pecas"}


def tipo_produto(nome):
    """Primeira palavra significativa do nome ("Espelho Oval LED" → "espelho")."""
    for p in curadoria._norm(nome):   # palavras em ordem, sem acento
        if p not in _GENERICAS and p not in curadoria.PARADAS and not p.isdigit():
            return p
    return nome.lower()[:10]


def curar(fila, candidatos, max_ia=None, max_achado=30):
    """Remove repetidos/parecidos, pede a nota de uau à IA e classifica em ouro/prata."""
    recentes = [r.get("nome", "") for r in fila["ofertas"].values()
                if r.get("nome") and r.get("status") in ("pendente", "postado")]
    mesmas = {(r.get("loja"), r.get("preco")) for r in fila["ofertas"].values()
              if r.get("loja") and r.get("status") in ("pendente", "postado")}
    unicos = []
    for o in sorted(candidatos, key=lambda x: (x["comissao"], x["vendas"]), reverse=True):
        chave = (o.get("loja"), o.get("preco"))
        if (o.get("loja") and chave in mesmas) or \
                any(curadoria.parecido(o["nome"], n, config.SIMILARIDADE_MAX) for n in recentes):
            continue
        unicos.append(o)
        recentes.append(o["nome"])
        mesmas.add(chave)
    print(f"🔁 Sem repetidos/parecidos: {len(unicos)} de {len(candidatos)}")
    # vaga reservada para possíveis 💎 achados (poucas vendas ficariam no fim da fila da IA)
    poucos = sorted((o for o in unicos if o["vendas"] < config.NIVEIS["prata"]["vendas"]),
                    key=lambda x: (x["nota"], x["comissao"]), reverse=True)[:max_achado]
    max_ia = max_ia or config.IA_MAX_POR_GARIMPO
    normais = [o for o in unicos if o["vendas"] >= config.NIVEIS["prata"]["vendas"]]
    # reveza as origens (IA, memória, categoria, loja, em alta, fixa) para o que veio do fundo
    # da busca também ser avaliado, e não só os de maior comissão
    grupos = {}
    for o in normais:
        grupos.setdefault(o.get("origem_busca", "?"), []).append(o)
    revezados = []
    while any(grupos.values()):
        for g in list(grupos):
            if grupos[g]:
                revezados.append(grupos[g].pop(0))
    unicos = revezados[:max_ia - len(poucos)] + poucos
    ganchos = {}
    notas = curadoria.notas_uau(unicos, ganchos=ganchos)
    if not notas:
        print(f"::warning::Curadoria por IA indisponível — usando nota de uau padrão {config.UAU_SEM_IA}.")
    aprovados, cont = [], {"ouro": 0, "achado": 0, "prata": 0, "descartado": 0}
    for o in unicos:
        o["uau"] = notas.get(o["id"], config.UAU_SEM_IA)
        o["gancho"] = ganchos.get(o["id"], "")
        o["uau"] = variedade.uau(o)   # produto de vitrine (smartwatch, bomba de ar…) tem teto
        if o.get("origem_busca") == "viral" and 6 <= o["uau"] < 10:
            o["uau"] += 1   # veio de um post que bombou em outra página: procura já comprovada
    olhar_fotos(unicos)
    for o in unicos:
        o["nivel"] = nivel(o)
        if not o["nivel"]:
            cont["descartado"] += 1
            continue
        cont[o["nivel"]] += 1
        # bônus para o que veio da busca profunda (termos da IA/memória): é o que dá cara de garimpo
        o["pontos"] = pontuar(o) + BONUS_NIVEL[o["nivel"]] + (8 if o.get("origem_busca") in ("ia", "memoria", "loja", "categoria", "em_alta") else 0)
        aprovados.append(o)
    orig = {}
    for o in aprovados:
        if o["nivel"] in ("ouro", "achado"):
            orig[o.get("origem_busca", "?")] = orig.get(o.get("origem_busca", "?"), 0) + 1
    print(f"🧭 Ouro/Achado por origem da busca: {orig}")
    fundo = [o for o in aprovados if o["nivel"] in ("ouro", "achado") and o.get("pagina_busca")]
    if fundo:   # teste de profundidade (27/10/2026): as páginas 9-12 dos mais vendidos rendem achado?
        raso = sum(1 for o in fundo if o["pagina_busca"] <= 8)
        print(f"📏 Ouro/Achado por página dos mais vendidos: 1-8 = {raso} | 9+ = {len(fundo) - raso}")
    print(f"🏅 Ouro: {cont['ouro']} | 💎 Achado escondido: {cont['achado']} | 🥈 Prata: {cont['prata']} | "
          f"descartados pela curadoria: {cont['descartado']}")
    return aprovados


def olhar_fotos(ofertas):
    """Finalistas do Instagram (uau alto): o Gemini olha a foto. Foto sem graça → só Telegram."""
    finalistas = sorted((o for o in ofertas if o.get("uau", 0) >= config.UAU_MINIMO_INSTAGRAM - 1),
                        key=lambda o: o.get("uau", 0), reverse=True)   # quem tem 8+ é olhado primeiro
    if not config.CURADORIA_FOTO or not finalistas:
        return
    notas = curadoria.notas_foto(finalistas)
    barrados = subiram = 0
    for o in finalistas:
        if o["id"] not in notas:
            continue
        o["foto_nota"] = notas[o["id"]]
        if notas[o["id"]] < config.FOTO_MINIMA and o["uau"] >= config.UAU_MINIMO_INSTAGRAM:
            barrados += 1
            print(f"   📷 foto fraca ({notas[o['id']]:.0f}) → só Telegram: {o['nome'][:60]}")
        elif (notas[o["id"]] >= config.FOTO_FORTE and config.UAU_MINIMO_INSTAGRAM - 1 <= o["uau"] < config.UAU_MINIMO_INSTAGRAM
              and not marcas.eh_marca(o)):   # marca já ganhou +1 por ser oficial: não sobe de novo pela foto
            o["uau"] = float(config.UAU_MINIMO_INSTAGRAM)   # ideia boa + foto que para o feed: vale o Instagram
            subiram += 1
            print(f"   📷 foto forte ({notas[o['id']]:.0f}) → sobe para o Instagram: {o['nome'][:60]}")
    print(f"📷 Fotos avaliadas: {len(notas)} de {len(finalistas)} | barradas: {barrados} | subiram pela foto: {subiram}")


def julgar_marcas(ofertas):
    """Catálogo das marcas oficiais passa pela mesma IA (com bônus de loja oficial)."""
    if not ofertas:
        return
    ganchos = {}
    notas = curadoria.notas_uau(ofertas, ganchos=ganchos)
    for o in ofertas:
        base = notas.get(o["id"], config.UAU_SEM_IA)
        o["uau"] = min(10.0, base + config.MARCA_BONUS_UAU) if base > 0 else 0.0
        o["gancho"] = ganchos.get(o["id"], "")
    olhar_fotos(ofertas)   # loja oficial também tem que ter foto que chama atenção (e o nome vago não engana)


def julgar_ml(ofertas):
    """Mais vendidos do Mercado Livre: mesma IA de "uau" e mesma olhada na foto (sem bônus de loja oficial)."""
    if not ofertas:
        return
    ganchos = {}
    notas = curadoria.notas_uau(ofertas, ganchos=ganchos)
    for o in ofertas:
        o["uau"] = notas.get(o["id"], config.UAU_SEM_IA)
        o["gancho"] = ganchos.get(o["id"], "")
    olhar_fotos(ofertas)


def garimpar(buscar=shopee.buscar_ofertas):
    fila = carregar_fila()
    limpar_fila(fila)
    memoria = busca_profunda.carregar()
    escolhidas = busca_profunda.escolher_palavras(memoria)
    candidatos = curar(fila, coletar_candidatos(fila, buscar, escolhidas, memoria))
    busca_profunda.registrar(memoria, escolhidas, candidatos)
    busca_profunda.salvar(memoria)
    # Marcas oficiais (Awin: Shark Ninja, Arno): catálogo da marca, regras próprias — entra depois da curadoria da Shopee/AliExpress
    shark = awin.candidatos(fila, lambda f, i: ja_usado(f, i) or i in ids_da_ana(), julgar=julgar_marcas)
    for o in shark:
        o["so_telegram"] = so_telegram(fila, o["id"])
    candidatos = candidatos + shark
    # Mercado Livre (04/11/2026): mais vendidos das categorias da vez, pela mesma IA de "uau"
    # 08/11/2026 (Fred): o ML tem vaga própria na fila (carrossel diário só do ML). mercadolivre.candidatos já
    # tira repetição de família e o que já está na fila; aqui só não pode bater família com o resto da rodada.
    ml = mercadolivre.candidatos(fila, ja_usado, julgar=julgar_ml, palavras=[(c, p) for c, p, _ in escolhidas])
    lojas_na_fila = {}
    for r in fila["ofertas"].values():   # só conta quem ainda pode ir para o Instagram (regra antiga não ocupa vaga)
        if r["status"] == "pendente" and r.get("loja") and "gancho" in r:
            lojas_na_fila[r["loja"]] = lojas_na_fila.get(r["loja"], 0) + 1
    escolhidos = selecionar(candidatos, config.OFERTAS_POR_GARIMPO, variedade.contar_pendentes(fila), lojas_na_fila)
    fams_rodada = {variedade.familia(o) for o in escolhidos}
    for o in ml:
        if variedade.familia(o) in fams_rodada:
            continue
        fams_rodada.add(variedade.familia(o))
        if camadas.conhecido(o) and not variedade.diferenciado(o):
            o["camada"] = "conhecido"
            o["motivo_conhecido"] = camadas.motivo_conhecido(o)
        escolhidos.append(o)
    print(f"🛒 Mercado Livre: {sum(o.get('plataforma') == 'mercadolivre' for o in escolhidos)} entram na fila (vaga própria)")
    fontes_ia = 0
    for o in escolhidos:
        texto = legenda.gerar(o)
        o["titulo"], o["legenda"] = texto["titulo"], texto["legenda"]
        fontes_ia += texto["fonte"] == "ia"
        # a arte/Reels é gerada só na hora de postar (não ocupa espaço no repositório)
        o.update({"status": "pendente",
                  "criado_em": agora().strftime(FMT), "postado_em": "", "id_post": ""})
        fila["ofertas"][o["id"]] = o
        selo = SELO[o["nivel"]]
        print(f"{selo} {o['categoria']:<11} R$ {o['preco_fmt']:>8}  comissão R$ {o['comissao']:.2f} "
              f"({o['comissao_pct']:.0f}%)  {o['vendas']} vendas  uau {o['uau']:.0f}  {o['titulo']}")
    try:
        from . import pedidos
        pedidos.atender(fila)
    except Exception as e:
        print(f"::warning::Pedidos do Zé não foram atendidos: {e}")
    fila["ultimo_garimpo"] = agora().strftime(FMT)
    salvar_fila(fila)
    pend = sum(1 for r in fila["ofertas"].values() if r["status"] == "pendente")
    print(f"\n🏁 {len(escolhidos)} novas ofertas ({fontes_ia} com legenda da IA). Pendentes na fila: {pend}.")
    if escolhidos and fontes_ia == 0 and config.GROQ_API_KEY:
        print("::warning::Nenhuma legenda saiu da IA — veja os avisos da Groq acima.")
    return escolhidos


if __name__ == "__main__":
    try:
        garimpar()
    except Exception as e:
        print(f"::error::{e}")
        sys.exit(1)
