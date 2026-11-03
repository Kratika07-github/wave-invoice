"""Try AI extraction on a file without uploading it anywhere in the app.

    cd backend && source venv/bin/activate
    python -m app.scripts.try_extraction ~/Downloads/some_po.pdf

Prints the text source, the extracted values, and which fields would get
"Review it once". Uses the same .env settings as the app.
"""

import json
import sys
from pathlib import Path

from app.core import document_extract, llm
from app.core.document_images import page_images
from app.core.document_text import extract_text, guess_doc_type


def main(path: str) -> None:
    file = Path(path).expanduser()
    if not file.exists():
        sys.exit(f"No such file: {file}")
    info = llm.describe()
    print(f"AI: {'on' if info['enabled'] else 'OFF'} · {info['provider']} · text model {info['model']} · vision {info['vision_model']}")
    if not info["enabled"]:
        sys.exit("Add GROQ_API_KEY to backend/.env first.")

    result = extract_text(file, file.name)
    text, source = result.text, "text"
    if result.status == "scanned":
        print("Scanned file — reading it with the vision model...")
        images, _ = page_images(file, file.name)
        text, source = document_extract.transcribe_scan(images), "ai_vision"
    elif result.status != "text_ready":
        sys.exit(f"Couldn't read the file: {result.error}")

    print(f"Read {len(text or '')} characters ({source}). Extracting...")
    doc_type = guess_doc_type(file.name, text)
    values, conf = document_extract.extract(text, file.name, doc_type, source=source)
    values.pop("evidence", None)
    print(json.dumps(values, indent=2, ensure_ascii=False))
    review = document_extract.low_confidence_paths(conf)
    print("\nReview it once:", ", ".join(review) if review else "nothing — all fields confident")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python -m app.scripts.try_extraction <file>")
    main(sys.argv[1])
