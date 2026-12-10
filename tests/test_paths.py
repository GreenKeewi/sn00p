from sn00p.paths import cache_dir, data_dir, tools_dir


def test_sn00p_home_overrides_dirs(monkeypatch, tmp_path):
    home = tmp_path / "sn00p"
    monkeypatch.setenv("SN00P_HOME", str(home))

    assert data_dir() == home
    assert tools_dir() == home / "tools"
    assert cache_dir().is_relative_to(home)
    assert all(path.is_dir() for path in (data_dir(), cache_dir(), tools_dir()))
