from spelunking.log import open_log


def test_log_writes_one_timestamped_line_per_entry(tmp_path):
    path = tmp_path / "spelunking.log"
    log = open_log(path)
    log("hello")
    log("two\nlines")
    lines = path.read_text().splitlines()
    assert len(lines) == 2 and lines[0].endswith("hello") and lines[1].endswith("two lines")
    assert lines[0][:4].isdigit()


def test_log_creates_its_folder(tmp_path):
    path = tmp_path / "new" / "deeper" / "spelunking.log"
    open_log(path)("hi")
    assert path.read_text().strip().endswith("hi")


def test_log_rolls_over_when_large(tmp_path):
    path = tmp_path / "spelunking.log"
    log = open_log(path, max_bytes=300)
    for _ in range(60):
        log("x" * 20)
    assert path.stat().st_size <= 400
    assert (tmp_path / "spelunking.log.1").exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["spelunking.log", "spelunking.log.1"]


def test_log_never_raises(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    log = open_log(blocker / "spelunking.log")  # the folder cannot be created
    log("still fine")
