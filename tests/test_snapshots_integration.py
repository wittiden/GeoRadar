import pytest
from sqlalchemy import select

from app.models import SourceSnapshot
from app.services.snapshots import save_snapshot

pytestmark = pytest.mark.integration


def test_snapshot_infers_json_item_count(db):
    content = b'{"nodes": [{"node": {"Nid": "1"}}, {"node": {"Nid": "2"}}]}'
    save_snapshot(db, source="test", dataset="monitoring.json", url=None, content=content)
    snapshot = db.scalar(select(SourceSnapshot))
    assert snapshot is not None
    assert snapshot.item_count == 2


def test_snapshot_infers_rss_item_count(db):
    content = (
        b"<rss><channel>"
        b"<item><title>A</title></item>"
        b"<item><title>B</title></item>"
        b"<item><title>C</title></item>"
        b"</channel></rss>"
    )
    save_snapshot(db, source="test", dataset="feed.xml", url=None, content=content)
    snapshot = db.scalar(select(SourceSnapshot))
    assert snapshot is not None
    assert snapshot.item_count == 3


def test_snapshot_does_not_invent_item_count_for_html(db):
    save_snapshot(db, source="test", dataset="map.html", url=None, content=b"<html><body>no items</body></html>")
    snapshot = db.scalar(select(SourceSnapshot))
    assert snapshot is not None
    assert snapshot.item_count is None
