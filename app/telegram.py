import requests

class TelegramAlerter:
    def __init__(self, bot_token, chat_id):
        self.url = 'https://api.telegram.org/bot' + bot_token + '/sendMessage'
        self.chat_id = chat_id

    def send(self, message):
        response = requests.post(self.url, data={
            'chat_id': self.chat_id, 'text': message, 'disable_web_page_preview': True
        }, timeout=20)
        response.raise_for_status()
        if not response.json().get('ok'):
            raise RuntimeError('Telegram did not accept the message')
