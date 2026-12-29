from pathlib import Path

from app.ai.document_ingestion import (
    load_document,
    chunk_document
)

from app.ai.knowledge_index import index_chunks


def main():

    knowledge_base = (
        Path(__file__).resolve().parents[1]
        / "knowledge_base"
    )

    all_chunks = []

    for file_path in sorted(knowledge_base.glob("*.md")):

        text = load_document(file_path)

        chunks = chunk_document(
            text,
            file_path.name
        )

        all_chunks.extend(chunks)

    stats = index_chunks(all_chunks)

    for key, value in stats.items():
        print(f"{key}: {value}")

if __name__ == "__main__":
    main()