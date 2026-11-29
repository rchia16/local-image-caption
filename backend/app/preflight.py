import argparse
import io
import os
import sys

from PIL import Image, ImageDraw

from app.config import local_vlm_url
from app.services.vision import LocalVision


def main(argv: list[str] | None = None):
    parser = argparse.ArgumentParser(description="Test a loopback VLM with a synthetic image")
    parser.add_argument("--model", default=os.environ.get("VLM_MODEL", ""))
    parser.add_argument("--base-url", default=os.environ.get("VLM_BASE_URL", "http://127.0.0.1:8001/v1"))
    args = parser.parse_args(argv)
    if not args.model.strip():
        parser.error("provide --model or set VLM_MODEL")
    try:
        base_url = local_vlm_url(args.base_url)
    except ValueError:
        parser.error("use a loopback HTTP /v1 URL with an explicit port")
    try:
        fixture = Image.new("RGB", (96, 96), "white")
        ImageDraw.Draw(fixture).rectangle((25, 25, 71, 71), fill="green")
        jpeg = io.BytesIO()
        fixture.save(jpeg, format="JPEG")
        vision = LocalVision(base_url, args.model)
        vision.ready()
        vision.observe(jpeg.getvalue())
    except Exception:
        sys.exit("VLM preflight failed. Check the local endpoint, model, and response compatibility.")
    print("Configured model is listed and returned a schema-valid response to a synthetic image.")


if __name__ == "__main__":
    main()
