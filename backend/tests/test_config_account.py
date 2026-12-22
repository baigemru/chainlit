"""`[UI.account]` in `UISettings`.

The section travels to the client as a plain field of `UISettings`
(`project.py` dumps it with `msgspec.to_builtins`), so the decode path is the
contract: a TOML table has to produce the same values the constructor does,
and the shipped example has to be one of those tables.
"""

import tomllib

import msgspec
import pytest

from chainlit.config import DEFAULT_CONFIG_STR, AccountSection, UISettings


class TestAccountSection:
    def test_absent_section_is_none(self):
        # No table means no row in the user menu; an app opts in.
        assert msgspec.convert({"name": "test"}, type=UISettings).account is None

    def test_a_table_fills_every_default(self):
        ui = msgspec.convert({"name": "test", "account": {}}, type=UISettings)

        assert ui.account == AccountSection(enabled=True, title="")

    def test_a_present_table_is_enabled_unless_it_says_otherwise(self):
        """Unlike `mobile_notice`: writing the table *is* the opt-in here, so
        the default has to be on or the row would never appear."""
        ui = msgspec.convert({"name": "test", "account": {}}, type=UISettings)
        assert ui.account is not None
        assert ui.account.enabled is True

        off = msgspec.convert(
            {"name": "test", "account": {"enabled": False}}, type=UISettings
        )
        assert off.account is not None
        assert off.account.enabled is False

    def test_a_wrong_type_is_refused(self):
        with pytest.raises(msgspec.ValidationError):
            msgspec.convert({"enabled": "yes"}, type=AccountSection)

    def test_every_key_reaches_the_client_payload(self):
        payload = msgspec.to_builtins(
            UISettings(name="test", account=AccountSection(title="Личный кабинет"))
        )

        assert payload["account"] == {"enabled": True, "title": "Личный кабинет"}


class TestTheSchemaIsNotConfigured:
    """The form the client draws is derived from the `@cl.account` Struct and
    added to `/project/settings` by the controller. It must not be reachable
    from a TOML table: a `schema` key a deployment could write would be a
    second description of a shape the Struct already describes, free to
    disagree with it — which is exactly what the retired widget layer was.
    """

    def test_the_section_has_no_schema_field(self):
        fields = {field.name for field in msgspec.structs.fields(AccountSection)}

        assert "schema" not in fields

    def test_a_toml_table_that_sets_one_is_refused(self):
        """A `schema` written into the TOML is a second description of a
        shape the Struct already describes, free to disagree with it. The
        decoder says so by name rather than dropping it."""
        with pytest.raises(msgspec.ValidationError, match="schema"):
            msgspec.convert(
                {
                    "name": "test",
                    "account": {
                        "title": "Кабинет",
                        "schema": {"properties": {"x": {}}},
                    },
                },
                type=UISettings,
            )


def _example_block() -> str:
    """The `[UI.account]` example from the template, uncommented."""
    lines = DEFAULT_CONFIG_STR.splitlines()
    start = lines.index("# [UI.account]")
    block = []
    for line in lines[start:]:
        if not line.startswith("# "):
            break
        block.append(line.removeprefix("# "))
    return "\n".join(block)


class TestShippedExample:
    def test_the_template_is_still_toml(self):
        # The example is commented out, so it must not change what the
        # template parses to for anyone who never touches it.
        parsed = tomllib.loads(DEFAULT_CONFIG_STR)

        assert "account" not in parsed["UI"]

    def test_the_example_decodes(self):
        table = tomllib.loads(_example_block())["UI"]["account"]

        section = msgspec.convert(table, type=AccountSection)

        assert section.enabled is True
        assert section.title == "Account"
