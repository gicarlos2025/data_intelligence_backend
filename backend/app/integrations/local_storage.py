import os
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile
from uuid import UUID


class LocalFileStorage:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()

    def _path(self, tenant_id: UUID, key: str) -> Path:
        relative = PurePosixPath(key)
        tenant_root = self.root / str(tenant_id)
        if (
            not relative.parts
            or relative.is_absolute()
            or ".." in relative.parts
            or "\\" in key
            or tenant_root.is_symlink()
        ):
            raise ValueError("Chave de armazenamento inválida")
        target = (tenant_root / relative).resolve()
        if not target.is_relative_to(tenant_root) or target == tenant_root:
            raise ValueError("Chave de armazenamento inválida")
        return target

    def write(self, tenant_id: UUID, key: str, content: bytes) -> None:
        target = self._path(tenant_id, key)
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with NamedTemporaryFile(dir=target.parent, delete=False) as staging:
            temporary = Path(staging.name)
            try:
                staging.write(content)
                staging.close()
                os.replace(temporary, target)
            finally:
                temporary.unlink(missing_ok=True)

    def read(self, tenant_id: UUID, key: str) -> bytes:
        return self._path(tenant_id, key).read_bytes()

    def delete(self, tenant_id: UUID, key: str) -> None:
        self._path(tenant_id, key).unlink(missing_ok=True)
