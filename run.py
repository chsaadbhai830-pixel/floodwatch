"""Start the dashboard on this computer."""
import argparse
import threading
import time
import webbrowser
from pathlib import Path

import uvicorn


def open_dashboard(server, address):
    for _ in range(150):
        if server.started:
            webbrowser.open(address)
            return
        time.sleep(0.2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--open", action="store_true", help="Open the dashboard in your browser")
    args = parser.parse_args()

    frontend = Path(__file__).resolve().parent / "frontend" / "dist" / "index.html"
    if not frontend.is_file():
        parser.exit(1, "Dashboard files missing. Extract the complete ZIP before starting.\n")

    address = f"http://127.0.0.1:{args.port}"
    config = uvicorn.Config("backend.app:app", host="127.0.0.1", port=args.port, use_colors=False)
    server = uvicorn.Server(config)
    if args.open:
        threading.Thread(target=open_dashboard, args=(server, address), daemon=True).start()
    print(f"FloodWatch is starting at {address}", flush=True)
    server.run()
    return 0 if server.started else 1


if __name__ == "__main__":
    raise SystemExit(main())
