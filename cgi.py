"""Compatibility shim for the removed cgi module."""

from email.message import Message


def parse_header(line):
    message = Message()
    message["content-type"] = line
    params = message.get_params(header="content-type", unquote=True)
    if not params:
        return line, {}

    value, *pairs = params
    return value[0], {key.lower(): value for key, value in pairs}
