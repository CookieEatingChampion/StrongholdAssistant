from pathlib import Path

import shutil

assets_dir = Path(__file__).parent.parent.resolve() / "assets"


def configure_ocr_model():
    ocr_dir = assets_dir / "resource" / "model" / "ocr"
    if ocr_dir.exists():
        return
    local_model = assets_dir / "ocr"
    if not local_model.exists():
        raise FileNotFoundError(f"OCR model not found: {local_model}")
    shutil.copytree(local_model, ocr_dir)


if __name__ == "__main__":
    configure_ocr_model()

    print("OCR model configured.")
