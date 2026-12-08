from ichkg.catalog import Catalog
from ichkg.models import Record, SnapshotInfo


def make_catalog(tmp_path) -> Catalog:
    return Catalog(tmp_path / "catalog.db")


def test_snapshot_is_idempotent(tmp_path):
    with make_catalog(tmp_path) as catalog:
        info = SnapshotInfo(
            source_id="openkg_ich",
            url="http://example.com/nodes.csv",
            path="snapshots/openkg_ich/2026-11-21/abc.csv",
            sha256="abc",
            size=3,
        )
        first = catalog.add_snapshot(info)
        second = catalog.add_snapshot(info)
        assert first == second
        assert catalog.stats()["snapshots"] == 1


def test_upsert_record_overwrites(tmp_path):
    with make_catalog(tmp_path) as catalog:
        record = Record(
            source_id="openkg_ich",
            record_key="k1",
            name="麻柳刺绣",
            category="传统美术",
            batch="第二批",
            region="四川省广元市",
        )
        catalog.upsert_record(record)
        record.region = "四川省广元市剑阁县"
        catalog.upsert_record(record)
        catalog.commit()

        stats = catalog.stats()
        assert stats["records"] == 1
        assert stats["records_by_source"]["openkg_ich"] == 1
