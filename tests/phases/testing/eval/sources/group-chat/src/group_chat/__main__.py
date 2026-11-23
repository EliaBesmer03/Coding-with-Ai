"""Run the group chat ASGI application with a single Uvicorn worker."""
from __future__ import annotations

import os

import uvicorn

HOST = os.environ.get('GROUP_CHAT_HOST', '0.0.0.0')
PORT = int(os.environ.get('GROUP_CHAT_PORT', '8000'))


# @trace -> NFR-1, CON-2
def main() -> None:
    """Start the application on the planned port."""
    uvicorn.run('group_chat.app:app', host=HOST, port=PORT, workers=1)


if __name__ == '__main__':
    main()
