"""Reviewed protocol index; runtime loading never reads the source Markdown."""
from hashlib import sha256
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class MassiveCatalog(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)

    version: Literal[1]
    source_file: Literal['massive_WebSocket_plug_in_guide.md']
    source_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    products: tuple[Literal['stocks'], Literal['options']]
    ws_parameters: dict[str, tuple[str, ...]]
    rest_concurrency_per_product: Literal[10]
    rest_paths: tuple[str, ...]
    source_sections: dict[str, tuple[int, int]]
    constraints: tuple[str, ...]


def load_catalog(path: Path) -> MassiveCatalog:
    path = Path(path)
    data = path.read_bytes()
    expected = path.with_suffix('.sha256').read_text(encoding='ascii').strip()
    # Git checkouts may convert text to CRLF; the reviewed representation is LF.
    canonical = data.replace(b'\r\n', b'\n')
    if len(data) > 65536 or sha256(canonical).hexdigest() != expected:
        raise ValueError('Catalog integrity check failed')
    return MassiveCatalog.model_validate_json(data)


def check_source(catalog: MassiveCatalog, source: Path) -> bool:
    """Offline maintenance check; a new hash still requires human protocol review."""
    canonical = Path(source).read_bytes().replace(b'\r\n', b'\n')
    return sha256(canonical).hexdigest() == catalog.source_sha256
