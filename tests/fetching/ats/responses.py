"""A minimal resolver reply: a JSON body or a page's text, a status and
optional headers."""


class AtsResponse:
    def __init__(self, body=None, status_code=200, headers=None, text=""):
        self._body = body
        self.text = text
        self.status_code = status_code
        self.headers = headers or {}

    def json(self):
        return self._body
