import argparse
import asyncio
import getpass
import logging
import platform
from logging.handlers import RotatingFileHandler
from pathlib import Path

import httpx
import keyring

from .client import Connector, server_url
from .workstation import Workstation

SERVICE = "Draw Pivot Connector"


def main():
    parser = argparse.ArgumentParser(description="Draw Pivot 本地连接器")
    parser.add_argument(
        "action", choices=["pair", "run", "detect"], nargs="?", default="run"
    )
    parser.add_argument("--server", default="http://127.0.0.1:8765")
    parser.add_argument("--name", default=platform.node()[:64] or "CAD")
    args = parser.parse_args()
    home = Path.home() / ".drawpivot" / "connector"
    try:
        base = server_url(args.server)
        station = Workstation(home)
        if args.action == "detect":
            print(station.environment().model_dump_json(indent=2))
            return
        if args.action == "pair":
            code = getpass.getpass("请输入 Web 工作区中的一次性配对码：").strip()
            response = httpx.post(
                base + "/api/pair",
                json={"name": args.name, "code": code},
                trust_env=False,
                timeout=15,
            )
            if response.status_code in (403, 422):
                parser.error("配对码无效、过期或已使用")
            response.raise_for_status()
            keyring.set_password(SERVICE, base, response.json()["token"])
            print(
                f"配对成功。运行 uv run python -m backend.connector run --server {base} 连接工作区。"
            )
            return
        token = keyring.get_password(SERVICE, base)
        if not token:
            parser.error("本机尚未绑定该工作区，请先执行 pair")
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s %(levelname)s %(message)s",
            handlers=[
                logging.StreamHandler(),
                RotatingFileHandler(
                    home / "connector.log",
                    maxBytes=2_000_000,
                    backupCount=3,
                    encoding="utf8",
                ),
            ],
        )
        logging.getLogger("httpx").setLevel(logging.WARNING)
        asyncio.run(Connector(station).run(base, token))
    except (ValueError, OSError, keyring.errors.KeyringError, httpx.HTTPError) as error:
        parser.error(str(error))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
