"""변환 MCP 엔드포인트를 현재 런타임 공개 주소(CONVERTER_PUBLIC_URL)로 맞춘다.

엔드포인트는 변환할 때 DB에 저장되므로, 런타임 주소가 바뀌면(예: start.bat이 연 터널 주소, 다시 localhost) 다시 맞춰야 한다.
실행(루트에서): .venv\\Scripts\\python.exe -m src.converter.endpoints
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from src.catalog.models import Asset, AssetSource
from src.shared.config import settings


def sync_endpoints(db: Session, base: str | None = None) -> int:
    """변환 MCP 자산의 엔드포인트를 `{base}/mcp/{자산ID}`로 바꾼다. 반환: 바뀐 건수."""
    base = (base or settings.CONVERTER_PUBLIC_URL).rstrip("/")
    changed = 0
    for asset in db.query(Asset).filter(Asset.source == AssetSource.MCP_CONVERTED).all():
        want = f"{base}/mcp/{asset.id}"
        if asset.endpoint != want:
            asset.endpoint = want
            changed += 1
    db.flush()
    return changed


def main() -> None:
    from src.shared.db.session import SessionLocal

    with SessionLocal() as db:
        n = sync_endpoints(db)
        db.commit()
    print(f"MCP endpoints -> {settings.CONVERTER_PUBLIC_URL.rstrip('/')}/mcp/<id> ({n} changed)")


if __name__ == "__main__":
    main()
