#!/usr/bin/env python
import os
import sys
import django
import logging
import time

# Configuração do Django
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

# Configuração de logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)

# Sem token, o serviço fica parado de propósito, avisando de tempos em tempos.
# Sair não adiantaria: o compose (restart: unless-stopped) subiria o processo de
# novo em seguida, e o log viraria uma sequência de reinícios.
AVISO_SEM_TOKEN_A_CADA = 60 * 60


def esperar_sem_token():
    while True:
        print("⚠️ TELEGRAM_BOT_TOKEN vazio: o bot não vai iniciar. Defina o token no .env "
              "e recrie o serviço (docker compose up -d bot).", flush=True)
        time.sleep(AVISO_SEM_TOKEN_A_CADA)


def main():
    from django.conf import settings

    if not settings.TELEGRAM_BOT_TOKEN:
        esperar_sem_token()

    print("🚀 Iniciando Bot do Telegram...")

    from telegram_bot.handlers import TelegramBot
    bot = TelegramBot()

    print("✅ Bot inicializado!")
    print("📱 Envie /start para seu bot no Telegram")
    print("⏹️  Pressione Ctrl+C para parar\n")

    try:
        # Espera até a thread do bot morrer (falha de rede ao iniciar, token
        # recusado, polling parado). Aí sai com erro para o Docker reiniciar.
        while not bot.failed.wait(1):
            pass
    except KeyboardInterrupt:
        print("\n👋 Encerrando bot...")
        return 0

    print("🔴 O bot parou de ouvir mensagens. Encerrando para o Docker reiniciar.", flush=True)
    return 1


if __name__ == "__main__":
    sys.exit(main())
