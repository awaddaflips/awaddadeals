import re
import statistics


def tokens(title):
    ignored = {'the', 'and', 'for', 'with', 'from', 'game', 'video', 'new', 'used', 'tested', 'working', 'complete', 'edition'}
    return {w for w in re.findall(r'[a-z0-9]+', title.lower()) if len(w) > 1 and w not in ignored}


def estimate_value(item, candidates, minimum=3):
    target = tokens(item.get('title', ''))
    prices = []
    for candidate in candidates:
        if candidate.get('itemId') == item.get('itemId'):
            continue
        other = tokens(candidate.get('title', ''))
        if not target or not other:
            continue
        similarity = len(target & other) / max(1, len(target | other))
        if similarity < 0.45:
            continue
        try:
            price = float(candidate.get('price', {}).get('value'))
        except (TypeError, ValueError):
            continue
        if price > 0:
            prices.append(price)
    if len(prices) < minimum:
        return None, len(prices)
    return float(statistics.median(prices)), len(prices)
