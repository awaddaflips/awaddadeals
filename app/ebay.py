import base64
import time
import requests

class EbayClient:
    TOKEN_URL = 'https://api.ebay.com/identity/v1/oauth2/token'
    SEARCH_URL = 'https://api.ebay.com/buy/browse/v1/item_summary/search'

    def __init__(self, client_id, client_secret, marketplace_id, postal_code=None):
        self.client_id = client_id
        self.client_secret = client_secret
        self.marketplace_id = marketplace_id
        self.postal_code = postal_code
        self.token = None
        self.expires_at = 0

    def access_token(self):
        if self.token and time.time() < self.expires_at - 60:
            return self.token
        basic = base64.b64encode((self.client_id + ':' + self.client_secret).encode()).decode()
        response = requests.post(self.TOKEN_URL, headers={
            'Authorization': 'Basic ' + basic,
            'Content-Type': 'application/x-www-form-urlencoded'
        }, data={'grant_type': 'client_credentials', 'scope': 'https://api.ebay.com/oauth/api_scope'}, timeout=20)
        response.raise_for_status()
        data = response.json()
        self.token = data['access_token']
        self.expires_at = time.time() + int(data.get('expires_in', 7200))
        return self.token

    def search(self, query, limit=50):
        headers = {
            'Authorization': 'Bearer ' + self.access_token(),
            'X-EBAY-C-MARKETPLACE-ID': self.marketplace_id
        }
        if self.postal_code:
            headers['X-EBAY-C-ENDUSERCTX'] = 'contextualLocation=country=US,zip=' + self.postal_code
        response = requests.get(self.SEARCH_URL, params={
            'q': query, 'limit': min(limit, 200), 'sort': 'newlyListed', 'fieldgroups': 'EXTENDED'
        }, headers=headers, timeout=25)
        response.raise_for_status()
        return response.json().get('itemSummaries', [])
