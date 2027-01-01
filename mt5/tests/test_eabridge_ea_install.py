import pytest

from mt5.eabridge.ea_install import EA_SOURCE, install_ea


def test_copies_the_ea_source_into_mql5_experts(tmp_path):
    dest = install_ea(tmp_path)

    assert dest == tmp_path / "MQL5" / "Experts" / "GoldBotBridge.mq5"
    assert dest.is_file()
    assert dest.read_bytes() == EA_SOURCE.read_bytes()


def test_creates_the_experts_folder_if_missing(tmp_path):
    data_folder = tmp_path / "does" / "not" / "exist"

    dest = install_ea(data_folder)

    assert dest.is_file()


def test_overwrites_a_previous_copy(tmp_path):
    dest_dir = tmp_path / "MQL5" / "Experts"
    dest_dir.mkdir(parents=True)
    (dest_dir / "GoldBotBridge.mq5").write_text("stale")

    dest = install_ea(tmp_path)

    assert dest.read_bytes() == EA_SOURCE.read_bytes()


def test_raises_if_bundled_ea_source_is_missing(tmp_path, monkeypatch):
    monkeypatch.setattr("mt5.eabridge.ea_install.EA_SOURCE", tmp_path / "nonexistent.mq5")

    with pytest.raises(FileNotFoundError):
        install_ea(tmp_path)
