"""A minimal board reply for producer-shaped listing fixtures."""

import requests


class BoardResponse:
    status_code = 200

    def __init__(self, body, status: int | None = None):
        self.body = body
        if status is not None:
            self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} Client Error")

    def json(self):
        return self.body

    @property
    def text(self):
        return self.body

    @property
    def content(self):
        return self.body
