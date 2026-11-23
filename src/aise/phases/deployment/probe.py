"""aise-authored probe programs (fixed text, data only: never executed on the host).

`HEALTHCHECK_SNIPPET` runs inside the application container as its healthcheck:
`python -c <snippet> <scheme> <port> <path>`. `PROBE_SCRIPT` runs in a separate trusted probe
container on the verification network and reports one JSON line per request.
"""

HEALTHCHECK_SNIPPET = (
    "import ssl,sys,urllib.error,urllib.request\n"
    "s,p,path=sys.argv[1:4]\n"
    "c=ssl._create_unverified_context() if s=='https' else None\n"
    "try:\n"
    "    code=urllib.request.urlopen(f'{s}://127.0.0.1:{p}{path}',timeout=5,context=c).status\n"
    "except urllib.error.HTTPError as e:\n"
    "    code=e.code\n"
    "except Exception:\n"
    "    sys.exit(1)\n"
    "sys.exit(0 if code<500 else 1)\n"
)

# argv: <mode> <scheme> <host> <port> <deadline_s> <path> [<path> ...]
# mode "ready": poll the first path until any status < 500 or the deadline; one JSON line.
# mode "probe": request every path once, without following redirects; one JSON line each.
PROBE_SCRIPT = """\
import http.client, json, ssl, sys, time

mode, scheme, host, port, deadline = sys.argv[1:6]
paths = sys.argv[6:]
port, deadline = int(port), float(deadline)


def request(path):
    started = time.monotonic()
    if scheme == "https":
        context = ssl._create_unverified_context()  # throwaway certificate of this run
        connection = http.client.HTTPSConnection(host, port, timeout=10, context=context)
    else:
        connection = http.client.HTTPConnection(host, port, timeout=10)
    try:
        connection.request("GET", path, headers={"Accept": "text/html,application/json"})
        response = connection.getresponse()
        body = response.read(512).decode("utf-8", "replace")
        return {"path": path, "status": response.status, "body": body,
                "elapsed": time.monotonic() - started}
    except Exception as exc:
        return {"path": path, "error": type(exc).__name__ + ": " + str(exc)[:200],
                "elapsed": time.monotonic() - started}
    finally:
        connection.close()


if mode == "ready":
    end = time.monotonic() + deadline
    result = request(paths[0])
    while ("error" in result or result["status"] >= 500) and time.monotonic() < end:
        time.sleep(1)
        result = request(paths[0])
    print(json.dumps(result), flush=True)
else:
    for path in paths:
        print(json.dumps(request(path)), flush=True)
"""

# Checks that each named file exists and is non-empty under /volume (mounted read-only).
VOLUME_CHECK_SCRIPT = """\
import json, os, sys
print(json.dumps({name: os.path.isfile(os.path.join('/volume', name))
                  and os.path.getsize(os.path.join('/volume', name)) > 0
                  for name in sys.argv[1:]}))
"""


def healthcheck_command(scheme: str, port: int, path: str) -> list[str]:
    return ["python", "-c", HEALTHCHECK_SNIPPET, scheme, str(port), path]
