"""Publica um post de marca aprovado pelo Fred (artes em manuais/, textos em manuais/posts.json).

Uso: python -m src.publicar_manual <nome>      (ex.: ze1, ana2)
Trava: o post só sai na conta do perfil indicado no posts.json, e o token tem que ser dessa conta.
Se existir manuais/<nome>.mp4, o post sai como Reels (vídeo); senão, como foto (<nome>.png).
Trava anti-duplicata: cada post sai uma vez só (registro em data/manuais_publicados.json).
"""
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import config, instagram, postar, telegram

RAIZ = Path(__file__).resolve().parent.parent
POSTS = RAIZ / "manuais" / "posts.json"
REGISTRO = RAIZ / "data" / "manuais_publicados.json"
BRT = timezone(timedelta(hours=-3))


def _ler(caminho, padrao):
    try:
        return json.loads(caminho.read_text(encoding="utf-8"))
    except Exception:
        return padrao


def enviar_whatsapp(nome, p):
    """Manda a arte e a legenda no seu Telegram privado, para você postar no WhatsApp.
    24/12/2026: com o botão 📲 Compartilhar no WhatsApp (página zap.html lê data/zap/manual-<nome>.jpg|.txt,
    que o workflow grava no fim), igual ao kit do workflow 17."""
    if p["perfil"] != "garimpo":
        raise SystemExit("Só o Garimpo VIP vai para o WhatsApp. Post da Ana não sai daqui.")
    from PIL import Image
    from . import whatsapp_kit
    zid = f"manual-{nome}"
    whatsapp_kit.PASTA_ZAP.mkdir(parents=True, exist_ok=True)
    Image.open(RAIZ / "manuais" / f"{nome}.png").convert("RGB").save(whatsapp_kit.PASTA_ZAP / f"{zid}.jpg", quality=92)
    (whatsapp_kit.PASTA_ZAP / f"{zid}.txt").write_text(p["legenda"], encoding="utf-8")
    botao = {"text": "📲 Compartilhar no WhatsApp", "url": whatsapp_kit.PAGINA_ZAP + zid}
    with open(whatsapp_kit.PASTA_ZAP / f"{zid}.jpg", "rb") as f:
        telegram._api("sendPhoto", data={"chat_id": os.getenv("TELEGRAM_CHAT_PRIVADO", "").strip(),
                                         "caption": p["legenda"][:1000],
                                         "reply_markup": json.dumps({"inline_keyboard": [[botao]]})},
                      files={"photo": f})
    print(f"📲 {nome} enviado no seu Telegram privado com o botão Compartilhar no WhatsApp "
          "(o botão funciona assim que o registro for salvo, no fim desta rodada)")


def enviar_tiktok(nome, p):
    """24/12/2026: manda a arte como rascunho no app do TikTok (@vipgarimpo4) e o kit no Telegram privado.
    A arte em JPG (o TikTok não aceita PNG) é gerada pelo workflow em site/manuais/<nome>.jpg antes do deploy."""
    if p["perfil"] != "garimpo":
        raise SystemExit("Só o Garimpo VIP vai para o TikTok.")
    from . import tiktok_kit
    arte = RAIZ / "site" / "manuais" / f"{nome}.jpg"
    if not arte.exists():
        raise SystemExit(f"Falta {arte}: o passo 'Preparar a arte no site' não gerou o JPG.")
    base = (os.getenv("PAGES_URL") or "").rstrip("/")
    if base:
        postar._esperar_url(f"{base}/manuais/{nome}.jpg")
    tiktok_kit.enviar([str(arte)], p.get("legenda_tiktok") or p["legenda"])


def enviar_telegram_canal(nome, p, url=None):
    """Vídeo do post no canal do Telegram. 01/01/2027: o upload de 16 MB deu timeout na virada; agora o Telegram
    baixa o vídeo pelo link do site (até 20 MB) e só se isso falhar o arquivo é enviado daqui."""
    chat = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not chat:
        raise RuntimeError("TELEGRAM_CHAT_ID ausente")
    legenda = (p.get("legenda_telegram") or p["legenda"])[:1000]
    if url:
        try:
            return telegram._api("sendVideo", data={"chat_id": chat, "video": url, "caption": legenda,
                                                    "supports_streaming": "true"})
        except Exception as e:
            print(f"::warning::Telegram pelo link falhou ({e}); enviando o arquivo")
    with open(RAIZ / "manuais" / f"{nome}.mp4", "rb") as f:
        return telegram._api("sendVideo", data={"chat_id": chat, "caption": legenda, "supports_streaming": "true"},
                             files={"video": f})


def outros_canais(nome, p, url, ig_id):
    """28/12/2026 (vídeo de Ano Novo, pedido do Fred: "todos os canais"): com "todos_canais": true no posts.json,
    o Reels também vai para o story, a página do Facebook, o canal do Telegram, o TikTok (rascunho) e o seu
    Telegram privado (para repassar no Canal/Status do WhatsApp). Cada canal é tentado sozinho: se um falhar,
    os outros seguem e o Reels do Instagram já publicado não se perde. YouTube segue travado pelo token."""
    feitos = {}

    def tenta(canal, func):
        try:
            func()
            feitos[canal] = "ok"
            print(f"✅ {nome}: {canal} ok")
        except Exception as e:
            feitos[canal] = f"erro: {str(e)[:200]}"
            print(f"::warning::{nome}: {canal} falhou: {e}")

    def story():
        c = instagram.criar_story(ig_id, video_url=url)
        instagram.aguardar_container(c)
        instagram.publicar(ig_id, c)

    def facebook_():
        from . import facebook
        if not facebook.configurado():
            raise RuntimeError("FB_PAGE_ID/FB_PAGE_TOKEN ausentes")
        facebook.postar_video(url, p.get("legenda_facebook") or p["legenda"])

    def _video_telegram(chat, legenda):
        with open(RAIZ / "manuais" / f"{nome}.mp4", "rb") as f:
            telegram._api("sendVideo", data={"chat_id": chat, "caption": legenda[:1000],
                                             "supports_streaming": "true"}, files={"video": f})

    def canal_telegram():
        enviar_telegram_canal(nome, p, url)

    def tiktok_():
        from . import tiktok_kit
        tiktok_kit.enviar_video(url, p.get("legenda_tiktok") or p["legenda"])

    def whatsapp():
        chat = os.getenv("TELEGRAM_CHAT_PRIVADO", "").strip()
        if not chat:
            raise RuntimeError("TELEGRAM_CHAT_PRIVADO ausente")
        _video_telegram(chat, "📲 Para o Canal e o Status do WhatsApp: encaminhe este vídeo com a legenda abaixo.\n\n"
                        + (p.get("legenda_whatsapp") or p["legenda"]))

    tenta("story", story)
    tenta("facebook", facebook_)
    tenta("telegram", canal_telegram)
    tenta("tiktok", tiktok_)
    tenta("whatsapp", whatsapp)
    return feitos


def rodar(nome, destino="instagram"):
    posts = {p["nome"]: p for p in _ler(POSTS, [])}
    p = posts.get(nome)
    if not p:
        raise SystemExit(f"Post {nome} não existe em manuais/posts.json")
    if destino == "whatsapp":
        return enviar_whatsapp(nome, p)
    if destino == "tiktok":
        return enviar_tiktok(nome, p)
    if destino == "telegram":   # 01/01/2027: reenviar só o vídeo ao canal do Telegram
        base = (os.getenv("PAGES_URL") or "").rstrip("/")
        url = f"{base}/manuais/{nome}.mp4" if base else None
        if url:
            postar._esperar_url(url)
        enviar_telegram_canal(nome, p, url)
        print(f"✅ {nome} enviado ao canal do Telegram")
        return
    if p["perfil"] != config.PERFIL:
        raise SystemExit(f"Post {nome} é do perfil {p['perfil']}, mas a rodada é {config.PERFIL}. Nada foi publicado.")
    registro = _ler(REGISTRO, {})
    if nome in registro:
        print(f"⏭️  {nome} já foi publicado em {registro[nome]['em']}. Nada a fazer.")
        return
    base = (os.getenv("PAGES_URL") or "").rstrip("/")
    if not base:
        raise RuntimeError("PAGES_URL ausente: o deploy do GitHub Pages não rodou.")
    video = (RAIZ / "manuais" / f"{nome}.mp4").exists()
    url = f"{base}/manuais/{nome}.{'mp4' if video else 'png'}"
    postar._esperar_url(url)
    ig_id = instagram.conferir_conta()["user_id"]
    if video:
        cont = instagram.criar_container(ig_id, p["legenda"], video_url=url)
    else:
        cont = instagram.criar_container(ig_id, p["legenda"], imagem_url=url)
    instagram.aguardar_container(cont)
    media_id = instagram.publicar(ig_id, cont)
    registro[nome] = {"media_id": media_id, "perfil": p["perfil"],
                      "em": datetime.now(BRT).strftime("%d/%m/%Y %H:%M")}
    if video and p.get("todos_canais") and p["perfil"] == "garimpo":
        registro[nome]["extras"] = outros_canais(nome, p, url, ig_id)
    REGISTRO.parent.mkdir(parents=True, exist_ok=True)
    REGISTRO.write_text(json.dumps(registro, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"✅ {nome} publicado em @{config.ARROBA.lstrip('@')} (media {media_id})")


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        raise SystemExit("Uso: python -m src.publicar_manual <nome> [instagram|whatsapp|tiktok|telegram]")
    rodar(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "instagram")
