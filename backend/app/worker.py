import argparse
import fcntl
import os
import sys

from app.config import settings_from_env
from app.db import Database
from app.services.importer import run_next, work_forever
from app.services.vision import LocalVision, MockVision
from app.synthetic import manifest_for


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true", help="Process one queued job and exit")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        settings = settings_from_env()
        manifest = manifest_for(settings)
        db = Database(settings.data_root)
        db.migrate()
        fd = os.open(settings.data_root / "worker.lock", os.O_CREAT | os.O_NOFOLLOW | os.O_RDWR, 0o600)
        with os.fdopen(fd, "r+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            vision = MockVision() if manifest is not None else LocalVision(settings.vlm_base_url, settings.vlm_model)
            if args.once:
                run_next(settings, db, manifest, vision)
            else:
                work_forever(settings, db, manifest, vision)
    except KeyboardInterrupt:
        pass
    except Exception:
        sys.exit("Worker stopped. Check private configuration, state permissions and worker availability.")


if __name__ == "__main__":
    main()
