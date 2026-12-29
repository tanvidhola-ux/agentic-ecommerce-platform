"""Preview the Markdown chunks without indexing or loading models."""
from pathlib import Path
from app.ai.ingestion.loader import load_document
from app.ai.ingestion.chunker import chunk_document


def main():
    knowledge_base = Path(__file__).resolve().parents[3] / "knowledge_base"
    for file_path in sorted(knowledge_base.glob("*.md")):
        for chunk in chunk_document(load_document(file_path), file_path.name):
            print(chunk)
            print()


if __name__ == "__main__":
    main()
