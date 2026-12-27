class CommerceError(Exception):
    """A rule said no. The code is for programs; the message tells a person or an AI what to do next."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message
