"""Start the web interface:  python -m analyzer.web [--port 8737] [--dir PROJECT_FOLDER]"""

import argparse
from pathlib import Path

from analyzer.web import create_app


def main() -> None:
    parser = argparse.ArgumentParser(description="Internship Analyzer web interface (local only)")
    parser.add_argument("--port", type=int, default=8737)  # not 5000: macOS AirPlay often holds that port
    parser.add_argument("--dir", type=Path, default=Path.cwd(),
                        help="project folder holding profile.yaml, postings/ and applications.yaml")
    args = parser.parse_args()
    print(f"Open http://127.0.0.1:{args.port} in your browser. Press Ctrl+C to stop.")
    # 127.0.0.1 = this computer only. debug stays off: the debugger would let a web page run code.
    create_app(args.dir).run(host="127.0.0.1", port=args.port, debug=False)


if __name__ == "__main__":
    main()
