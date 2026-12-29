import re
from pathlib import Path


def load_document(file_path):

    text = file_path.read_text(encoding="utf-8")

    return text


def chunk_document(text, source):

    sections = re.split(r"(?m)^##[ \t]+", text)

    chunks = []

    for index, section in enumerate(
        sections[1:], start=1
    ):

        heading, _, content = section.partition("\n")

        chunks.append({
            "chunk_id": f"{source}:{index}",
            "source": source,
            "section": heading.strip(),
            "text": content.strip()
        })

    return chunks

if __name__ == "__main__":

    knowledge_base = (
        Path(__file__).resolve().parents[2]
        / "knowledge_base"
    )

    for file_path in sorted(knowledge_base.glob("*.md")):

        text = load_document(file_path)

        chunks = chunk_document(
            text,
            file_path.name
        )

        for chunk in chunks:
            print(chunk)
            print()