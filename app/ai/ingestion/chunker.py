import re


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
