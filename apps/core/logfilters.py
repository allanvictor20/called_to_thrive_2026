import logging
import re

# Addresses that contain a secret: confirmation links, password reset links and join codes.
_SECRET_PATH = re.compile(r"(/(?:verify/email|password/reset|join)/)[^\s\"'?]+")


class RedactSecretLinks(logging.Filter):
    """Django logs the address of a failed request. Hide the secret part so logs cannot be used to open accounts."""

    def filter(self, record):
        message = record.getMessage()
        clean = _SECRET_PATH.sub(r"\1<hidden>", message)
        if clean != message:
            record.msg, record.args = clean, ()
        return True
