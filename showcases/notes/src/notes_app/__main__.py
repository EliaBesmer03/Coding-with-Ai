from __future__ import annotations

import os

import uvicorn


# @trace -> class:NoteController, UC-1, REQ-1, REQ-2, REQ-6, CON-1
def main() -> None:
    port = int(os.environ.get('PORT', '8000'))
    uvicorn.run('notes_app.main:app', host='0.0.0.0', port=port)


if __name__ == '__main__':
    main()
