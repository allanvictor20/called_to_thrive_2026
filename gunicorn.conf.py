"""Gunicorn reads this file by itself from the folder it starts in.

The usual access log line holds the full address and the page before it. Those can contain confirmation
links, reset links and join codes, so only method, status, size and time are logged. The app's own
"ctt.request" log line has the page name and record IDs.
"""
access_log_format = '%(t)s method=%(m)s status=%(s)s bytes=%(B)s ms=%(M)s'
