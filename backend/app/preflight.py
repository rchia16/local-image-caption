import io
import sys

from PIL import Image, ImageDraw

from app.config import settings_from_env
from app.services.vision import LocalVision


def main():
    try:
        settings = settings_from_env()
        if settings.mode != "production":
            sys.exit("The local-model preflight requires production configuration.")
        fixture = Image.new("RGB", (96, 96), "white")
        ImageDraw.Draw(fixture).rectangle((25, 25, 71, 71), fill="green")
        jpeg = io.BytesIO()
        fixture.save(jpeg, format="JPEG")
        vision = LocalVision(settings.vlm_base_url, settings.vlm_model)
        vision.ready()
        vision.observe(jpeg.getvalue())
    except Exception:
        sys.exit("VLM preflight failed. Check the local endpoint, model, and response compatibility.")
    print("Configured model is listed and returned a schema-valid response to a synthetic image.")


if __name__ == "__main__":
    main()
