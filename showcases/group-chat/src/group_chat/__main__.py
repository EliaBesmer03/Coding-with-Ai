'''Run the browser chat server with uvicorn.'''

from __future__ import annotations

import os

import uvicorn


# @trace -> CON-2, UC-1, UC-2, UC-3, UC-4, UC-5, UC-6, UC-7
def main() -> None:
    port = int(os.environ.get('PORT', '8000'))
    uvicorn.run('group_chat.web:app', host='0.0.0.0', port=port, reload=False)


if __name__ == '__main__':
    main()
