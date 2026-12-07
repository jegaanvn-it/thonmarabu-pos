from app.database.selection import get_database_path, remember_database_path


def test_database_selection_defaults_to_configured_path(tmp_path):
    default = tmp_path / "data" / "thonmarabu.db"
    selected = get_database_path(
        default_path=default,
        selection_file=tmp_path / "selected.txt",
    )
    assert selected == default.resolve()


def test_explicit_development_database_choice_is_remembered(tmp_path):
    selection_file = tmp_path / "settings" / "selected.txt"
    selected = tmp_path / "development.db"

    written = remember_database_path(selected, selection_file=selection_file)

    assert written == selection_file
    assert (
        get_database_path(
            default_path=tmp_path / "original.db",
            selection_file=selection_file,
        )
        == selected.resolve()
    )
    assert list(selection_file.parent.glob("*.tmp")) == []


def test_environment_database_override_takes_precedence(tmp_path, monkeypatch):
    override = tmp_path / "environment.db"
    remember_database_path(
        tmp_path / "remembered.db",
        selection_file=tmp_path / "selected.txt",
    )
    monkeypatch.setenv("THONMARABU_DATABASE_PATH", str(override))

    assert (
        get_database_path(
            default_path=tmp_path / "default.db",
            selection_file=tmp_path / "selected.txt",
        )
        == override.resolve()
    )
