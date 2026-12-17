from pathlib import Path

import uvicorn
from alembic import command
from alembic.config import Config


def main() -> None:
    config_path = Path(__file__).resolve().parents[1] / "alembic.ini"
    command.upgrade(Config(str(config_path)), "head")
    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, access_log=False)


if __name__ == "__main__":
    main()
