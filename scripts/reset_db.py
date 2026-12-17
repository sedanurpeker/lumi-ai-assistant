"""
Wipes Lumi's local state and recreates empty tables.
Useful during development when you want Lumi to start fresh.

Usage: python scripts/reset_db.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.config import get_config
from app.database.db import make_session_factory, init_db, Base


def main():
    config = get_config()
    engine, _ = make_session_factory(config.database_url)
    Base.metadata.drop_all(bind=engine)
    init_db(engine)
    print(f"Reset complete: {config.database_url}")


if __name__ == "__main__":
    main()
