"""Entry point: `gunicorn -c ../deploy/gunicorn.conf.py wsgi:app` from bite_service/.

ONE worker only - the job queue lives in this process (see app/jobs.py)."""
import logging

from app import create_app

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
app = create_app()

if __name__ == "__main__":
    import socket
    import sys

    HOST, PORT = "127.0.0.1", 8090
    # On Windows a second dev server can bind a port that is already in use without any error,
    # and the OLD one keeps answering - so a "restart" silently keeps running the old code.
    # Refuse to start while something already answers on the port.
    with socket.socket() as probe:
        probe.settimeout(0.5)
        if probe.connect_ex((HOST, PORT)) == 0:
            sys.exit(f"Port {PORT} is already in use: another Bite server (or something else) is still "
                     f"running there. Stop it first, e.g. in PowerShell:\n"
                     f"  Get-NetTCPConnection -LocalPort {PORT} -State Listen | "
                     f"% {{ Stop-Process -Id $_.OwningProcess }}")
    # Local development only. threaded=True so a stream does not block other requests.
    app.run(host=HOST, port=PORT, threaded=True)
