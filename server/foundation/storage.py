import os
from pathlib import Path
from shutil import copyfileobj
from tempfile import NamedTemporaryFile
from typing import BinaryIO
from uuid import UUID


class LocalStorage:
    def __init__(self, root: Path):
        self.root = root
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)

    def path(self, document_id: UUID) -> Path:
        return self.root / UUID(str(document_id)).hex

    def save(self, document_id: UUID, source: BinaryIO) -> None:
        temporary = None
        try:
            with NamedTemporaryFile(dir=self.root, prefix=".upload-", delete=False) as output:
                temporary = Path(output.name)
                copyfileobj(source, output)
            os.link(temporary, self.path(document_id))
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def delete(self, document_id: UUID) -> None:
        self.path(document_id).unlink(missing_ok=True)
