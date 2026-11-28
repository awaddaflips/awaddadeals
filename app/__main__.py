import argparse
import json
import logging
import time
from app.config import ROOT, load_settings
from app.ebay import EbayClient
from app.telegram import TelegramAlerter
from app.valuation import estimate_value
from app.gamepricefeed import GamePriceFeedClient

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


def get_shipping_cost(item, currency):
    """Return the cheapest explicitly quoted shipping cost, or None if unknown."""
    options = item.get('shippingOptions') or []
    costs = []
    for option in options:
        shipping = option.get('shippingCost') or {}
        shipping_currency = shipping.get('currency')
        if shipping.get('value') is not None:
            if shipping_currency and shipping_currency != currency:
                continue
            try:
                costs.append(float(shipping['value']))
            except (TypeError, ValueError):
                continue
        elif str(option.get('shippingCostType', '')).upper() == 'FREE':
            costs.append(0.0)
    if costs:
        return min(costs)
    if item.get('freeShipping') is True:
        return 0.0
    return None


def scan(settings, ebay, telegram, seen, gamepricefeed):
    sent = 0
    threshold = float(settings.get('deal_threshold', 0.60))
    minimum = int(settings.get('minimum_comparables', 3))
    pricefeed_minimum = int(settings.get('gamepricefeed_min_sales', 5))
    tax_rate = float(settings.get('estimated_sales_tax_rate', 0.0975))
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

            currency = item.get('price', {}).get('currency', 'USD')
            quote = None
            try:
                quote = gamepricefeed.quote_for_listing(title, pricefeed_minimum)
            except Exception:
                LOG.exception('GamePriceFeed lookup failed for %s; trying existing eBay comparables', title)

            if quote and currency != 'USD':
                LOG.info('Skipping GamePriceFeed comparison for non-USD listing %s', item_id)
                quote = None

            if quote:
                LOG.info('GamePriceFeed matched %s: $%.2f from %d sales (%s confidence)',
                         title, quote['value'], quote['count'], quote['confidence'])
                value = quote['value']
                count = quote['count']
                value_source = quote['source']
            else:
                LOG.info('No qualifying GamePriceFeed quote for %s; using existing valuation if available', title)
                # Keep existing valuation for hardware and listings GamePriceFeed
                # cannot safely identify. The alert labels this as active asking prices.
                value, count = estimate_value(item, results, minimum)
                value_source = 'eBay active asking-price comparables'

            if value is None or value <= 0:
                continue

            # If the item price alone is already over the threshold, shipping/tax
            # cannot make it a qualifying deal. Avoid an unnecessary details call.
            if price / value > threshold:
                continue

            try:
                details = ebay.item_details(item_id)
            except Exception:
                LOG.exception('Could not retrieve shipping details for %s', item_id)
                continue
            shipping = get_shipping_cost(details, currency)
            if shipping is None:
                LOG.info('Skipping %s because eBay did not provide a shipping quote', item_id)
                continue

            taxable_amount = price + shipping
            estimated_tax = taxable_amount * tax_rate
            total_cost = taxable_amount + estimated_tax
            ratio = total_cost / value
            if ratio <= threshold:
                gross_spread = value - total_cost
                message = (
                    '🎮 DEAL FOUND\n\n' + title + '\n\n'
                    + 'Item price: ' + currency + ' ' + format(price, '.2f') + '\n'
                    + 'Shipping: ' + currency + ' ' + format(shipping, '.2f') + '\n'
                    + 'Estimated tax (' + format(tax_rate * 100, '.2f') + '%): ' + currency + ' ' + format(estimated_tax, '.2f') + '\n'
                    + 'Estimated total cost: ' + currency + ' ' + format(total_cost, '.2f') + '\n'
                    + 'Estimated value: ' + currency + ' ' + format(value, '.2f') + '\n'
                    + 'Total cost vs. value: ' + format(ratio, '.1%') + '\n'
                    + 'Value minus purchase cost: ' + currency + ' ' + format(gross_spread, '.2f') + '\n'
                    + 'Market value source: ' + value_source + '\n'
                    + ('Sales behind estimate: ' + str(count) + ' (' + quote['confidence'] + ' confidence)\n' if quote else 'Comparable listings: ' + str(count) + '\n')
                    + item.get('itemWebUrl', '') + '\n\n'
                    + (quote['credit_text'] + ': ' + quote['link'] + '\n'
                       + 'Terms: ' + quote['terms'] + '\n\n' if quote else '')
                    + 'Tax and shipping are estimates. Sold-price estimates are guides, not appraisals; active eBay comparables are asking prices. Spread excludes resale fees and other costs.'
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
    ebay = EbayClient(
        settings['ebay_client_id'],
        settings['ebay_client_secret'],
        settings['ebay_marketplace_id'],
        settings.get('shipping_postal_code')
    )
    telegram = TelegramAlerter(settings['telegram_bot_token'], settings['telegram_chat_id'])
    seen = load_seen()
    gamepricefeed = GamePriceFeedClient()
    while True:
        LOG.info('Starting scan across %d search terms', len(settings['search_terms']))
        alerts = scan(settings, ebay, telegram, seen, gamepricefeed)
        try:
            gamepricefeed.save_cache()
        except Exception:
            LOG.exception('Could not save GamePriceFeed cache')
        LOG.info('Scan complete: %d alert(s)', alerts)
        if args.once:
            return
        time.sleep(max(30, int(settings.get('poll_interval_seconds', 90))))


if __name__ == '__main__':
    main()
