"""Keep the four-argument approval callback compatible with plain-text consumers."""


class Preview(str):
    def __new__(cls, text: str, **fields):
        value = super().__new__(cls, text)
        value.details = fields
        return value
