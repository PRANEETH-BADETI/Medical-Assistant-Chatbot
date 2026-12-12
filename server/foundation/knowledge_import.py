"""Import a dated NLM health-topic snapshot under the migration role."""
import argparse
import hashlib
import os
import re
from html.parser import HTMLParser
from urllib.request import Request, ProxyHandler, build_opener
from uuid import NAMESPACE_URL, uuid5
from xml.etree import ElementTree

from sqlalchemy.orm import Session
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from .answering import NoRedirect
from .assistant_models import KnowledgePassage
from .database import create_database_engine
from .embeddings import page_passages, vector_literal


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", help="Dated medlineplus.gov health-topic XML URL")
    args = parser.parse_args()
    if not re.fullmatch(r"https://medlineplus.gov/xml/mplus_topics_\d{4}-\d{2}-\d{2}\.xml", args.url):
        parser.error("Use an official dated MedlinePlus health-topic XML file")
    request = Request(args.url, headers={"User-Agent": "VitaAI-ReferenceImport/2.0"})
    with build_opener(ProxyHandler({}), NoRedirect).open(request, timeout=40) as response:
        content = response.read(40_000_001)
    if len(content) > 40_000_000 or b"<!ENTITY" in content:
        raise ValueError("Unexpected XML size or entity declarations")
    root = ElementTree.fromstring(content)
    version = re.search(r"\d{4}-\d{2}-\d{2}", args.url)[0]
    count = 0
    with Session(create_database_engine(os.environ["DATABASE_URL"], hide_parameters=True)) as db:
        existing = set(db.scalars(select(KnowledgePassage.id)).all())
        pending = []
        for topic in root.findall("health-topic"):
            if topic.get("language") != "English":
                continue
            url, title = topic.get("url", ""), topic.get("title", "")
            if not url.startswith("https://medlineplus.gov/") or not title:
                continue
            summary = topic.find("full-summary")
            if summary is None:
                continue
            plain = PlainText()
            plain.feed("".join(summary.itertext()))
            text = title + "\n" + " ".join(plain.parts)
            for index, passage in enumerate(page_passages(text)):
                identity = f"{url}#{version}-{index}"
                identifier = uuid5(NAMESPACE_URL, identity)
                if identifier in existing:
                    continue
                pending.append(dict(
                    id=identifier, slug="nlm-" + hashlib.sha256(identity.encode()).hexdigest()[:56],
                    title=title[:150], publisher="MedlinePlus, National Library of Medicine", url=url,
                    version=version, license="NLM public-domain health topic summary", active=True,
                    text=passage, embedding=vector_literal(passage),
                ))
                count += 1
        for offset in range(0, len(pending), 100):
            db.execute(insert(KnowledgePassage).values(pending[offset:offset + 100]).on_conflict_do_nothing())
        db.commit()
    print(f"Imported {count} MedlinePlus summary passages from {version}")


if __name__ == "__main__":
    main()
