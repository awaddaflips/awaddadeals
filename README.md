# awaddadeals

An eBay deal watcher for video games, consoles, and handheld systems. It checks newly listed items and sends Telegram alerts when the asking price is at or below 60% of an estimated value.

The first version uses comparable active eBay listings to estimate value. Active asking prices are not completed-sale prices, so estimates can be imperfect. Alerts show the estimate and number of comparisons.

## Setup

1. Add your eBay Browse API Client ID and Client Secret.
2. Create a Telegram bot and obtain its bot token and chat ID.
3. Copy .env.example to .env and fill in your credentials.
4. Install Python 3.11+ and requirements from requirements.txt.
5. Run `python -m app --once` for one scan, or `python -m app` to keep scanning.

Edit config.yaml to change the 60% threshold, search terms, and polling interval. Never commit your real .env file or API tokens.

This is the initial scaffold; credentials and a successful test run are still required.