import argparse
import multiprocessing
from pathlib import Path

import uvicorn


def main():
    multiprocessing.freeze_support()
    parser = argparse.ArgumentParser(description="漫像交融本地服务")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--data-dir", type=Path)
    args = parser.parse_args()
    from .config import Settings
    from .main import create_app

    settings = Settings(data_dir=args.data_dir.resolve()) if args.data_dir else Settings()
    uvicorn.run(create_app(settings), host=args.host, port=args.port, access_log=False)


if __name__ == "__main__":
    main()
