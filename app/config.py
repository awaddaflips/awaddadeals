import os
from pathlib import Path
import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent

def load_settings():
    load_dotenv(ROOT / '.env')
    with (ROOT / 'config.yaml').open(encoding='utf-8') as f:
        settings = yaml.safe_load(f) or {}
    keys = ['EBAY_CLIENT_ID', 'EBAY_CLIENT_SECRET', 'TELEGRAM_BOT_TOKEN', 'TELEGRAM_CHAT_ID']
    missing = [key for key in keys if not os.getenv(key)]
    if missing:
        raise RuntimeError('Missing values in .env: ' + ', '.join(missing))
    settings['ebay_client_id'] = os.environ['EBAY_CLIENT_ID']
    settings['ebay_client_secret'] = os.environ['EBAY_CLIENT_SECRET']
    settings['ebay_marketplace_id'] = os.getenv('EBAY_MARKETPLACE_ID', 'EBAY_US')
    settings['telegram_bot_token'] = os.environ['TELEGRAM_BOT_TOKEN']
    settings['telegram_chat_id'] = os.environ['TELEGRAM_CHAT_ID']
    return settings
