from dispatch import migrate


def test_down_files_are_never_applied_on_the_way_up():
    names = [f.name for f in migrate.up_files()]
    assert names and not any(n.endswith(".down.sql") for n in names)


def test_header_detection(tmp_path):
    f = tmp_path / "x.sql"
    f.write_text("-- migrate: no-transaction\nSELECT 1;\n")
    assert migrate.no_transaction(f)
    f.write_text("SELECT 1;\n-- migrate: no-transaction\n")
    assert not migrate.no_transaction(f)
