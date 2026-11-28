import argparse
import json
import logging
import time
from app.config import ROOT, load_settings
from app.ebay import EbayClient
from app.telegram import TelegramAlerter
from app.valuation import estimate_value

LOG = logging.getLogger('awaddadeals')
SEEN_FILE = ROOT / 'data' / 'seen_items.json'


def load_seen():
    if not SEEN_FILE.exists():
        return set()
    try:
        return set(json.loads(SEEN_FILE.read_text(encoding='utf-8')))
    except (OSError, json.JSONDecodeError):
        LOG.warning('Could not read seen-items file; starting fresh')
        return set()


def save_seen(seen):
    SEEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    SEEN_FILE.write_text(json.dumps(sorted(seen), indent=2), encoding='utf-8')


def scan(settings, ebay, telegram, seen):
    sent = 0
    threshold = float(settings.get('deal_threshold', 0.60))
    minimum = int(settings.get('minimum_comparables', 3))
    excluded = [term.lower() for term in settings.get('exclude_terms', [])]
    for query in settings.get('search_terms', []):
        try:
            results = ebay.search(query)
        except Exception:
            LOG.exception('eBay search failed for %s', query)
            continue
        for item in results:
            item_id = item.get('itemId')
            if not item_id or item_id in seen:
                continue
            title = item.get('title', '')
            if any(term in title.lower() for term in excluded):
                seen.add(item_id)
                continue
            try:
                price = float(item.get('price', {}).get('value'))
            except (TypeError, ValueError):
                continue
            if price <= 0:
                continue
            value, count = estimate_value(item, results, minimum)
            if value is None or value <= 0:
                continue
            ratio = price / value
            if ratio <= threshold:
                currency = item.get('price', {}).get('currency', 'USD')
                message = (
                    '🎮 DEAL FOUND\n\n' + title + '\n\n'
                    + 'Price: ' + currency + ' ' + format(price, '.2f') + '\n'
                    + 'Estimated value: ' + currency + ' ' + format(value, '.2f') + '\n'
                    + 'Price vs. value: ' + format(ratio, '.0%') + '\n'
                    + 'Comparable listings: ' + str(count) + '\n\n'
                    + item.get('itemWebUrl', '') + '\n\n'
                    + 'Estimate uses active asking prices, not confirmed sold prices.'
                )
                try:
                    telegram.send(message)
                    sent += 1
                    LOG.info('Alert sent: %s', title)
                except Exception:
                    LOG.exception('Telegram alert failed for %s; will retry next scan', item_id)
                    continue
            seen.add(item_id)
    save_seen(seen)
    return sent


def main():
    parser = argparse.ArgumentParser(description='eBay games, consoles and handheld deal alerts')
    parser.add_argument('--once', action='store_true', help='Run one scan and exit')
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    settings = load_settings()
    ebay = EbayClient(settings['ebay_client_id'], settings['ebay_client_secret'], settings['ebay_marketplace_id'])
    telegram = TelegramAlerter(settings['telegram_bot_token'], settings['telegram_chat_id'])
    seen = load_seen()
    while True:
        LOG.info('Starting scan across %d search terms', len(settings['search_terms']))
        alerts = scan(settings, ebay, telegram, seen)
        LOG.info('Scan complete: %d alert(s)', alerts)
        if args.once:
            return
        time.sleep(max(30, int(settings.get('poll_interval_seconds', 90))))


if __name__ == '__main__':
    main()
