import json
import os
from pathlib import Path

import msgspec
import pytest

from chainlit import config as chainlit_config
from chainlit.config import (
    ChainlitConfig,
    ChainlitConfigOverrides,
    FeaturesSettings,
    HeaderLink,
    SpontaneousFileUploadFeature,
    UISettings,
)


@pytest.fixture
def translation_dir(tmp_path: Path) -> Path:
    """Minimal translation directory with a controlled set of locale files."""
    t_dir = tmp_path / "translations"
    t_dir.mkdir()

    files: dict[str, dict] = {
        "en-US.json": {"greeting": "Hello"},
        "es.json": {"greeting": "Hola"},
        "da-DK.json": {"greeting": "Hej"},
        "de-DE.json": {"greeting": "Hallo"},
        "zh-CN.json": {"greeting": "你好 CN"},
        "zh-TW.json": {"greeting": "你好 TW"},
    }
    for filename, content in files.items():
        (t_dir / filename).write_text(json.dumps(content), encoding="utf-8")

    return t_dir


class TestLoadTranslation:
    """Regression tests for the load_translation fallback chain."""

    @pytest.fixture(autouse=True)
    def no_packaged_translations(self, tmp_path: Path, monkeypatch):
        """The chain alone: an empty package directory, so only the app's
        copies answer and the equalities below stay exact."""
        empty = tmp_path / "pkg"
        empty.mkdir()
        monkeypatch.setattr(chainlit_config, "TRANSLATIONS_DIR", str(empty))

    def test_exact_match_regional(
        self,
        test_config: ChainlitConfig,
        translation_dir: Path,
        monkeypatch: pytest.MonkeyPatch,
    ):
        """Exact regional locale (da-DK) resolves directly to its file."""
        monkeypatch.setattr(
            chainlit_config, "config_translation_dir", str(translation_dir)
        )
        assert test_config.load_translation("da-DK") == {"greeting": "Hej"}

    def test_exact_match_base(
        self,
        test_config: ChainlitConfig,
        translation_dir: Path,
        monkeypatch: pytest.MonkeyPatch,
    ):
        """Exact base locale (es) resolves directly to its file."""
        monkeypatch.setattr(
            chainlit_config, "config_translation_dir", str(translation_dir)
        )
        assert test_config.load_translation("es") == {"greeting": "Hola"}

    def test_parent_fallback(
        self,
        test_config: ChainlitConfig,
        translation_dir: Path,
        monkeypatch: pytest.MonkeyPatch,
    ):
        """Regional locale (es-419) falls back to base file (es.json) when no exact match."""
        monkeypatch.setattr(
            chainlit_config, "config_translation_dir", str(translation_dir)
        )
        assert test_config.load_translation("es-419") == {"greeting": "Hola"}

    def test_regional_variant_lookup(
        self,
        test_config: ChainlitConfig,
        translation_dir: Path,
        monkeypatch: pytest.MonkeyPatch,
    ):
        """Base locale (da) resolves to regional file (da-DK.json) when no exact match exists."""
        monkeypatch.setattr(
            chainlit_config, "config_translation_dir", str(translation_dir)
        )
        assert test_config.load_translation("da") == {"greeting": "Hej"}

    def test_regional_variant_lookup_de(
        self,
        test_config: ChainlitConfig,
        translation_dir: Path,
        monkeypatch: pytest.MonkeyPatch,
    ):
        """Base locale (de) resolves to regional file (de-DE.json) via variant lookup."""
        monkeypatch.setattr(
            chainlit_config, "config_translation_dir", str(translation_dir)
        )
        assert test_config.load_translation("de") == {"greeting": "Hallo"}

    def test_regional_variant_sorted_deterministic(
        self,
        test_config: ChainlitConfig,
        translation_dir: Path,
        monkeypatch: pytest.MonkeyPatch,
    ):
        """When multiple regional variants exist, the first sorted match (zh-CN) is returned."""
        monkeypatch.setattr(
            chainlit_config, "config_translation_dir", str(translation_dir)
        )
        assert test_config.load_translation("zh") == {"greeting": "你好 CN"}

    def test_default_fallback_unknown_locale(
        self,
        test_config: ChainlitConfig,
        translation_dir: Path,
        monkeypatch: pytest.MonkeyPatch,
    ):
        """Completely unknown locale (xx) falls back to en-US."""
        monkeypatch.setattr(
            chainlit_config, "config_translation_dir", str(translation_dir)
        )
        assert test_config.load_translation("xx") == {"greeting": "Hello"}

    def test_default_fallback_base_without_regional_variant(
        self,
        test_config: ChainlitConfig,
        translation_dir: Path,
        monkeypatch: pytest.MonkeyPatch,
    ):
        """Base locale (fr) with no matching file at all falls back to en-US."""
        monkeypatch.setattr(
            chainlit_config, "config_translation_dir", str(translation_dir)
        )
        assert test_config.load_translation("fr") == {"greeting": "Hello"}


class TestTranslationLayering:
    """The package's file is the base, the app's copy is laid over it.

    ``init_config`` copies the packaged files once; a key the package gained in
    a later release never reached an app initialised before it, and the client
    drew ``...`` for it. The two are merged, section by section, so a release
    can add a string without the app touching its copies.
    """

    @pytest.fixture
    def dirs(self, tmp_path: Path, monkeypatch):
        pkg = tmp_path / "pkg"
        app = tmp_path / "app"
        pkg.mkdir()
        app.mkdir()
        monkeypatch.setattr(chainlit_config, "TRANSLATIONS_DIR", str(pkg))
        monkeypatch.setattr(chainlit_config, "config_translation_dir", str(app))
        return pkg, app

    @staticmethod
    def _write(directory: Path, name: str, content: dict) -> None:
        (directory / name).write_text(json.dumps(content), encoding="utf-8")

    def test_a_key_the_copy_never_saw_comes_from_the_package(
        self, test_config: ChainlitConfig, dirs
    ):
        pkg, app = dirs
        self._write(pkg, "ru.json", {"account": {"title": "Account", "new": "New"}})
        self._write(app, "ru.json", {"account": {"title": "Кабинет"}})

        assert test_config.load_translation("ru") == {
            "account": {"title": "Кабинет", "new": "New"}
        }

    def test_the_copy_wins_where_it_speaks(self, test_config: ChainlitConfig, dirs):
        pkg, app = dirs
        self._write(pkg, "ru.json", {"greeting": "Hello", "nav": {"a": "1", "b": "2"}})
        self._write(app, "ru.json", {"greeting": "Привет", "nav": {"b": "два"}})

        assert test_config.load_translation("ru") == {
            "greeting": "Привет",
            "nav": {"a": "1", "b": "два"},
        }

    def test_a_language_only_the_package_ships_still_resolves(
        self, test_config: ChainlitConfig, dirs
    ):
        # An app initialised before the package gained a language has no copy
        # of it; the wheel's own file answers on its own.
        pkg, _ = dirs
        self._write(pkg, "kk.json", {"greeting": "Сәлем"})

        assert test_config.load_translation("kk") == {"greeting": "Сәлем"}

    def test_the_fallback_chain_picks_one_stem_for_both_directories(
        self, test_config: ChainlitConfig, dirs
    ):
        # `es-419` has no file anywhere; the parent `es` is chosen once, and
        # both halves come from `es.json` rather than one from each language.
        pkg, app = dirs
        self._write(pkg, "es.json", {"greeting": "Hola", "extra": "x"})
        self._write(pkg, "en-US.json", {"greeting": "Hello", "extra": "en"})
        self._write(app, "es.json", {"greeting": "¡Hola!"})

        assert test_config.load_translation("es-419") == {
            "greeting": "¡Hola!",
            "extra": "x",
        }


class TestLoadSettings:
    """The TOML sections decode into the settings types."""

    def test_the_shipped_template_loads(self, tmp_path: Path, monkeypatch):
        """The template ``init_config`` writes is itself a valid config."""
        toml = tmp_path / "config.toml"
        toml.write_text(chainlit_config.DEFAULT_CONFIG_STR, encoding="utf-8")
        monkeypatch.setattr(chainlit_config, "config_file", str(toml))
        settings = chainlit_config.load_settings()
        assert settings["ui"].name == "Assistant"
        assert settings["project"].session_timeout == 3600
        assert settings["features"].spontaneous_file_upload.max_size_mb == 500

    def test_a_retired_key_is_refused_by_name(self):
        """A key no section declares stops the app, and says which key.

        ``hot_swap_chat_profile`` configured a feature this fork deleted. A
        decoder that walked past it would leave the deployment believing the
        line does something.
        """
        toml = {
            "features": {"hot_swap_chat_profile": True},
            "UI": {"name": "x"},
            "meta": {"generated_by": "9.9.9"},
        }
        with pytest.raises(msgspec.ValidationError, match="hot_swap_chat_profile"):
            chainlit_config.decode_settings(toml)

    def test_a_retired_table_is_refused_by_name(self):
        """Same for a whole retired table, ``[features.mcp]``."""
        toml = {
            "features": {"mcp": {"enabled": True}},
            "UI": {"name": "x"},
            "meta": {"generated_by": "9.9.9"},
        }
        with pytest.raises(msgspec.ValidationError, match="mcp"):
            chainlit_config.decode_settings(toml)

    def test_a_retired_project_key_is_refused(self):
        """``allow_origins`` promised CORS this fork never had."""
        toml = {
            "project": {"allow_origins": ["*"]},
            "UI": {"name": "x"},
            "meta": {"generated_by": "9.9.9"},
        }
        with pytest.raises(msgspec.ValidationError, match="allow_origins"):
            chainlit_config.decode_settings(toml)

    def test_an_unknown_top_level_table_is_refused(self):
        """No Struct sees a fifth table, so ``decode_settings`` checks itself."""
        toml = {
            "telemetry": {"enabled": True},
            "UI": {"name": "x"},
            "meta": {"generated_by": "9.9.9"},
        }
        with pytest.raises(ValueError, match="telemetry"):
            chainlit_config.decode_settings(toml)

    def test_a_wrong_type_is_refused_by_key(self):
        """Validation names the offending key, so the fix is findable."""
        toml = {
            "UI": {"name": "x", "cot": "loud"},
            "meta": {"generated_by": "9.9.9"},
        }
        with pytest.raises(msgspec.ValidationError, match=r"\$\.cot"):
            chainlit_config.decode_settings(toml)

    def test_the_wallet_table_decodes_with_defaults(self):
        """``[UI.wallet]`` needs only the endpoint; the rest has defaults."""
        toml = {
            "UI": {"name": "x", "wallet": {"label_url": "/billing/balance"}},
            "meta": {"generated_by": "9.9.9"},
        }
        wallet = chainlit_config.decode_settings(toml)["ui"].wallet
        assert wallet.label_url == "/billing/balance"
        assert wallet.refresh_interval == 60
        assert wallet.topup_url is None
        assert wallet.topup_target == "_blank"

    def test_the_wallet_names_the_account_sections_its_chip_opens(self):
        """``sections``: which account sections the chip's «Лимиты» shows.

        The engine knows nothing about money -- the application names its
        own sections, the client draws them with the account's form. None
        by default: the chip then opens the user menu, as before.
        """
        toml = {
            "UI": {
                "name": "x",
                "wallet": {
                    "label_url": "/billing/balance",
                    "sections": ["plan", "money"],
                },
            },
            "meta": {"generated_by": "9.9.9"},
        }
        ui = chainlit_config.decode_settings(toml)["ui"]
        assert ui.wallet.sections == ["plan", "money"]
        assert msgspec.to_builtins(ui)["wallet"]["sections"] == ["plan", "money"]

        bare = chainlit_config.decode_settings(
            {
                "UI": {"name": "x", "wallet": {"label_url": "/b"}},
                "meta": {"generated_by": "9.9.9"},
            }
        )["ui"].wallet
        assert bare.sections == []

    def test_a_wallet_section_list_must_be_names(self):
        toml = {
            "UI": {
                "name": "x",
                "wallet": {"label_url": "/b", "sections": "plan"},
            },
            "meta": {"generated_by": "9.9.9"},
        }
        with pytest.raises(msgspec.ValidationError, match="sections"):
            chainlit_config.decode_settings(toml)

    def test_a_wallet_section_name_must_be_a_string(self):
        toml = {
            "UI": {
                "name": "x",
                "wallet": {"label_url": "/b", "sections": ["plan", 1]},
            },
            "meta": {"generated_by": "9.9.9"},
        }
        with pytest.raises(msgspec.ValidationError, match="sections"):
            chainlit_config.decode_settings(toml)

    def test_a_wallet_without_its_endpoint_is_refused(self):
        toml = {
            "UI": {"name": "x", "wallet": {"topup_url": "/buy"}},
            "meta": {"generated_by": "9.9.9"},
        }
        with pytest.raises(msgspec.ValidationError, match="label_url"):
            chainlit_config.decode_settings(toml)


def test_app_root_comes_from_the_environment(tmp_path: Path):
    """``CHAINLIT_APP_ROOT`` decides where ``.chainlit/`` and ``.files/`` live.

    Read at import, so asserted in a fresh interpreter: the module under
    test is already imported here with this process's value.
    """
    import subprocess
    import sys

    out = subprocess.run(
        [sys.executable, "-c", "import chainlit.config as c; print(c.APP_ROOT)"],
        env={**os.environ, "CHAINLIT_APP_ROOT": str(tmp_path)},
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    assert out == str(tmp_path)
    assert (tmp_path / ".files").is_dir()


class TestWithOverrides:
    """A chat profile's ``config_overrides`` reshape the config the UI sees."""

    def test_nested_override_keeps_the_rest_of_the_section(
        self, test_config: ChainlitConfig
    ):
        """The cypress ``config_overrides`` shape: flip one flag, keep the rest.

        ``SpontaneousFileUploadFeature(enabled=False)`` must not blank
        ``accept`` and ``max_files``, or the UI would render an upload with
        no accepted types.
        """
        overrides = ChainlitConfigOverrides(
            ui=UISettings(name="Upload UI"),
            features=FeaturesSettings(
                spontaneous_file_upload=SpontaneousFileUploadFeature(enabled=False)
            ),
        )
        effective = test_config.with_overrides(overrides)

        assert effective.ui.name == "Upload UI"
        assert effective.ui.cot == test_config.ui.cot
        upload = effective.features.spontaneous_file_upload
        assert upload is not None
        assert upload.enabled is False
        base_upload = test_config.features.spontaneous_file_upload
        assert base_upload is not None
        assert upload.accept == base_upload.accept
        assert upload.max_files == base_upload.max_files
        assert effective.features.latex == test_config.features.latex
        # The base is untouched, and the process-wide sections are shared.
        assert base_upload.enabled is True
        assert test_config.ui.name == "Assistant"
        assert effective.code is test_config.code
        assert effective.project is test_config.project

    def test_no_overrides_is_the_same_config(self, test_config: ChainlitConfig):
        assert test_config.with_overrides(None) is test_config

    def test_a_list_field_overrides_whole(self, test_config: ChainlitConfig):
        """Header links replace, not append: a profile owns its header."""
        links = [HeaderLink(name="Balance", url="/billing/balance")]
        effective = test_config.with_overrides(
            ChainlitConfigOverrides(ui=UISettings(name="P", header_links=links))
        )
        assert effective.ui.header_links == links
        assert test_config.ui.header_links is None

    def test_the_settings_are_plain_data(self, test_config: ChainlitConfig):
        """The settings route hands ``ui`` and ``features`` to the UI as JSON."""
        dumped = msgspec.to_builtins(test_config.ui)
        assert dumped["name"] == "Assistant"
        assert dumped["header_links"] is None
        json.dumps(dumped)
