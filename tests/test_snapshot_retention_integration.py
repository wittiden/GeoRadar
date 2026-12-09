import pytest
from sqlalchemy import select

from app.models import SourceSnapshot
from app.services.snapshots import prune_snapshots, save_snapshot

pytestmark = pytest.mark.integration


def test_prune_keeps_structural_snapshot(db):
    save_snapshot(db, source="test", dataset="feed.xml", url=None, content=b"<rss><item>1</item></rss>")
    save_snapshot(
        db,
        source="test",
        dataset="orsha-ap-substances",
        url=None,
        content=b'{"nodes": []}',
    )
    deleted = prune_snapshots(db, retention_days=0)
    assert deleted == 1
    remaining = db.scalars(select(SourceSnapshot)).all()
    assert [snapshot.dataset for snapshot in remaining] == ["orsha-ap-substances"]
