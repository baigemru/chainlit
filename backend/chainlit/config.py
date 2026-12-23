"""Application configuration: ``.chainlit/config.toml`` plus what the CLI
and the ``@cl.*`` decorators register at runtime.

The TOML sections are ``msgspec.Struct`` types, decoded with
``msgspec.convert`` so a value of the wrong type or a literal outside its
choices is refused at startup, where a misspelled config is cheapest to fix.
A key no section declares is refused the same way, by name: a retired table
left behind by an older release (``[features.mcp]``, ``hot_swap_chat_profile``)
configures nothing, and silently ignoring it is how a deployment ends up
believing it turned something on.

``ChainlitConfig`` itself is a plain class, not a Struct: it is never decoded,
the CLI and ``reload_config`` reassign its sections, and tests patch methods
on it.
"""

import json
import os
import site
import sys
import tomllib
from dataclasses import dataclass, field
from importlib import util
from pathlib import Path
from typing import (
    TYPE_CHECKING,
    Any,
    Awaitable,
    Callable,
    Dict,
    List,
    Literal,
    Mapping,
    Optional,
    Sequence,
    Type,
    Union,
)

import msgspec
from msgspec import NODEFAULT, Struct, structs

from chainlit.logger import logger
from chainlit.translations import lint_translation_json
from chainlit.version import __version__

from ._utils import is_path_inside

if TYPE_CHECKING:
    from chainlit.action import Action
    from chainlit.message import Message
    from chainlit.protocol.payloads import ArtifactAddress
    from chainlit.types import (
        ChatProfile,
        Starter,
        StarterCategory,
        ThreadDict,
    )
    from chainlit.user import User

BACKEND_ROOT = os.path.dirname(__file__)
PACKAGE_ROOT = os.path.dirname(os.path.dirname(BACKEND_ROOT))
TRANSLATIONS_DIR = os.path.join(BACKEND_ROOT, "translations")


# Get the directory the script is running from
APP_ROOT = os.getenv("CHAINLIT_APP_ROOT", os.getcwd())

# Create the directory to store the uploaded files
FILES_DIRECTORY = Path(APP_ROOT) / ".files"
FILES_DIRECTORY.mkdir(exist_ok=True)

config_dir = os.path.join(APP_ROOT, ".chainlit")
public_dir = os.path.join(APP_ROOT, "public")
config_file = os.path.join(config_dir, "config.toml")
config_translation_dir = os.path.join(config_dir, "translations")

# Default config file created if none exists
DEFAULT_CONFIG_STR = f"""[project]
# List of environment variables to be provided by each user to use the app.
user_env = []

# Duration (in seconds) during which the session is saved when the connection is lost
session_timeout = 3600

# Duration (in seconds) of the user session expiry
user_session_timeout = 1296000  # 15 days

# Whether to persist user environment variables (API keys) to the database
# Set to true to store user env vars in DB, false to exclude them for security
persist_user_env = false

# Whether to mask user environment variables (API keys) in the UI with password type
# Set to true to show API keys as ***, false to show them as plain text
mask_user_env = false

# What is written into the thread when a session goes away with a question
# still on screen (a reload that landed on a new session, a closed tab): the
# form and the coroutine behind it are gone, and without this the turn simply
# stops. Set to "" for no trace at all.
# interrupted_ask_message = "The action was interrupted and has to be started again."

# What the engine writes into the thread when the user presses Stop. Set to ""
# when the application writes its own line from @cl.on_stop.
# stop_message = "Task manually stopped."

[features]
# Process and display HTML in messages. This can be a security risk (see https://stackoverflow.com/questions/19603097/why-is-it-dangerous-to-render-user-generated-html-or-javascript)
unsafe_allow_html = false

# Process and display mathematical expressions. This can clash with "$" characters in messages.
latex = false

# Enable rendering of user messages markdown
user_message_markdown = true

# Autoscroll new user messages at the top of the window
user_message_autoscroll = true

# Autoscroll new assistant messages
assistant_message_autoscroll = true

# Where an autoscrolled assistant message lands: "bottom" follows the stream, "top" pins it like a user message
# assistant_message_anchor = "bottom"

# Let a thread's author publish it: `GET /project/share/<id>` then answers to
# anyone with the link, and only for a thread whose author turned this on.
# There is no per-viewer rule -- a share link that asked who you are would
# not be a share link.
allow_thread_sharing = false

# Authorize users to spontaneously upload files with messages
[features.spontaneous_file_upload]
    enabled = true
    # Define accepted file types using MIME types
    # Examples:
    # 1. For specific file types:
    #    accept = ["image/jpeg", "image/png", "application/pdf"]
    # 2. For all files of certain type:
    #    accept = ["image/*", "audio/*", "video/*"]
    # 3. For specific file extensions:
    #    accept = {{ "application/octet-stream" = [".xyz", ".pdb"] }}
    # Note: Using "*/*" is not recommended as it may cause browser warnings
    accept = ["*/*"]
    max_files = 20
    max_size_mb = 500

[UI]
# Name of the assistant.
name = "Assistant"

# default_theme = "dark"

# Force a specific language for all users (e.g., "en-US", "he-IL", "fr-FR")
# If not set, the browser's language will be used
# language = "en-US"

# layout = "wide"

# default_sidebar_state = "open"  # Options: "open", "closed", "hidden"

# Offer the way back to the chat a profile hand-off came from. Hiding the button
# does not disable the return: a server-sent thread.open still reaches the parent.
# show_parent_thread_button = false

# Whether to prompt user confirmation on clicking 'New Chat'
confirm_new_chat = true

# Description of the assistant. This is used for HTML tags.
# description = ""

# Name shown under the icon when the app is installed to a home screen.
# About twelve characters fit before the launcher truncates; falls back to
# `name`.
# short_name = "Assistant"

# Chain of Thought (CoT) display mode. Can be "hidden", "tool_call" or "full".
cot = "full"

# CoT display layout. "list" shows each step individually, "compact" collapses into one summary line.
# cot_display = "list"

# Whether steps are expandable to show input/output details.
# show_step_details = true

# Specify a CSS file that can be used to customize the user interface.
# The CSS file can be served from the public directory or via an external link.
# custom_css = "/public/test.css"

# Specify additional attributes for a custom CSS file
# custom_css_attributes = "media=\\\"print\\\""

# Specify a JavaScript file that can be used to customize the user interface.
# The JavaScript file can be served from the public directory.
# custom_js = "/public/test.js"

# The style of alert boxes. Can be "classic" or "modern".
alert_style = "classic"

# Specify additional attributes for custom JS file
# custom_js_attributes = "async type = \\\"module\\\""

# Custom login page image, relative to public directory or external URL
# login_page_image = "/public/custom-background.jpg"

# Custom login page image filter (Tailwind internal filters, no dark/light variants)
# login_page_image_filter = "brightness-50 grayscale"
# login_page_image_dark_filter = "contrast-200 blur-sm"

# Specify a custom meta URL (used for meta tags like og:url)
# custom_meta_url = "https://github.com/Chainlit/chainlit"

# Specify a custom meta image url.
# custom_meta_image_url = "https://chainlit-cloud.s3.eu-west-3.amazonaws.com/logo/chainlit_banner.png"

# Load assistant logo directly from URL.
logo_file_url = ""

# Load assistant avatar image directly from URL.
default_avatar_file_url = ""

# Avatar size in pixels (default: 20).
# avatar_size = 20

# Optional link to a "Forgot password?" page, shown under the password field
# of the login form. Can also be set with the CHAINLIT_FORGOT_PASSWORD_URL
# environment variable, which takes precedence.
# login_page_forgot_password_url = "https://example.com/reset-password"

# Built-in header buttons kept in the header on a narrow screen; every other
# one moves into the header's overflow menu. Known names: "new_chat",
# "chat_profiles", "share", "readme", "api_keys", "theme", "user_nav", and
# "wordmark" -- which has no overflow rendering, so naming it is the only way
# a phone shows it at all.
# mobile_header = ["new_chat", "chat_profiles", "user_nav"]

# The welcome screen opens with the profile's icon, or the app logo when the
# profile names none. false starts it with the profile's description instead.
# welcome_avatar = true

# Draw `name` as a wordmark at the left of the header. A phone shows it only
# if `mobile_header` lists "wordmark".
# header_wordmark = false

# A runtime element that replaces the welcome screen: drawn above the composer
# with props.slot "top" and under it with "bottom".
# welcome_element = "Home"

# Pages of the application's own, drawn in the app's frame at /<path>.
# [[UI.pages]]
#     path = "tariffs"
#     element = "Tariffs"
#     title = "Тарифы"

# A phone opening the app is told the full application lives on a desktop,
# with a link to it. Off unless an app asks for it: most deployments have
# nothing a phone cannot do, and a pop-up nobody configured is a bug.
# [UI.mobile_notice]
#     enabled = true
#     mode = "dialog"                      # Optional, defaults to "dialog" (modal). "toast" is a non-blocking corner notice.
#     title = "Full version"               # Optional. Dialog heading; empty falls back to a text-only notice.
#     text = "The full application is available on a computer."
#     link_url = "/?device=pc"             # Optional. The query pins the desktop layout for the tab, so the notice stays away.
#     link_label = "Open the full version" # Optional.
#     dismiss_label = "Stay here"          # Optional. The dialog's second button.
#     frequency = "session"                # Optional, defaults to "session" (once per tab). "once" is per browser, "always" is every load.

# Specify optional one or more custom links in the header.
# [[UI.header_links]]
#     name = "Issues"
#     display_name = "Report Issue"
#     icon_url = "https://avatars.githubusercontent.com/u/128686189?s=200&v=4"  # Optional.
#     icon_url_light = "/public/icon_light.svg"  # Optional. Icon for the light theme; icon_url is the fallback.
#     icon_url_dark = "/public/icon_dark.svg"    # Optional. Icon for the dark theme; icon_url is the fallback.
#     icon_mask = false            # Optional. Render the icon with the current text color (theme-aware); requires a monochrome icon.
#     authenticated_only = false   # Optional. Only show the link to authenticated users.
#     url = "https://github.com/Chainlit/chainlit/issues"
#     target = "_blank" (default)  # Optional: "_self", "_parent", "_top".
#     label_url = "/my/endpoint"   # Optional. Endpoint returning {{"label": "..."}} used as the button text; a click re-fetches instead of navigating.
#     label_refresh_interval = 60  # Optional. Re-fetch the label every N seconds.
#     collapse_on_mobile = true    # Optional, defaults to true. false keeps the link in the header on a narrow screen.

# Login buttons that skip the provider's own login page and go straight to one
# identity provider behind it. Only a provider that brokers others can offer
# these; `hint` is the alias configured there (Keycloak's `kc_idp_hint`).
# [[UI.idp_shortcuts]]
#     id = "vk"                      # The path segment: /auth/oauth/<provider>/idp/vk
#     hint = "vkid"                  # What the broker is told.
#     label = "Sign in with VK"      # The button's text, verbatim.
#     icon_url = "/public/vk.svg"    # Optional.
#     icon_url_light = "/public/vk_light.svg"  # Optional. Fallback: icon_url.
#     icon_url_dark = "/public/vk_dark.svg"    # Optional. Fallback: icon_url.

# The account page (`/account`), filled from the msgspec Struct the app registers with
# `@cl.account`. The row in the user menu appears only when this table is present.
# [UI.account]
#     enabled = true
#     title = "Account"    # Optional. Menu row and page heading; empty uses the UI translation.

# The user's balance: a compact chip in the header beside the avatar and a block
# in the avatar's menu with a top-up button. `label_url` answers
# {{"label": "257 credits", "short": "257 cr.", "tone": "ok"|"low"|"debt", "note": "...",
#   "plan": "...", "plan_url": "/account?tab=..."}} -- only `label` is required.
# [UI.wallet]
#     label_url = "/billing/balance"
#     refresh_interval = 60          # Optional. Seconds; 0 disables periodic refresh.
#     topup_url = "/billing/buy"     # Optional. Without it the menu has no top-up button.
#     topup_target = "_blank"        # Optional: "_self", "_parent", "_top".
#     topup_label = ""               # Optional. Empty uses the UI translation.
#     sections = ["plan", "money"]   # Optional. Account sections the chip opens as «Limits»;
#                                    # empty: the chip opens the user menu.

# The LangGraph Agent Server behind `cl.AgentGraph` (pip extra `agent-server`).
# Secrets are named by the environment variable holding them, never written here.
# [agent_server]
# url = "http://localhost:2024"
# api_key_env = "LANGGRAPH_API_KEY"
# The URL the server posts a finished run to; empty means no webhook.
# webhook_url = "http://my-app:8000/agent-server/webhook"
# webhook_path = "/agent-server/webhook"
# webhook_token_env = "AGENT_SERVER_WEBHOOK_TOKEN"
# webhook_token_header = "X-Chainlit-Webhook-Token"
# grant_secret_env = "AGENT_SERVER_GRANT_SECRET"

[meta]
generated_by = "{__version__}"
"""


DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000
DEFAULT_ROOT_PATH = ""


class Settings(Struct, kw_only=True, forbid_unknown_fields=True):
    """Base of every TOML section.

    ``kw_only`` because the sections are built from tables, never
    positionally, and a positional constructor would silently bind a value
    to the wrong field when one is added.

    ``forbid_unknown_fields`` because the alternative is a config file that
    lies: a key nothing reads looks exactly like a key that works. msgspec
    names the offending key and the table it sits in, which is the whole
    diagnosis.
    """


class RunSettings(Settings):
    """What the ``chainlit run`` command line sets; never read from TOML."""

    # Name of the module (python file) used in the run command
    module_name: Optional[str] = None
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    ssl_cert: Optional[str] = None
    ssl_key: Optional[str] = None
    root_path: str = DEFAULT_ROOT_PATH
    headless: bool = False
    watch: bool = False
    no_cache: bool = False
    debug: bool = False
    ci: bool = False


class SpontaneousFileUploadFeature(Settings):
    enabled: Optional[bool] = None
    accept: Optional[Union[List[str], Dict[str, List[str]]]] = None
    max_files: Optional[int] = None
    max_size_mb: Optional[int] = None


class FeaturesSettings(Settings):
    spontaneous_file_upload: Optional[SpontaneousFileUploadFeature] = None
    latex: bool = False
    user_message_markdown: bool = True
    user_message_autoscroll: bool = True
    assistant_message_autoscroll: bool = True
    # Where a new assistant message lands when it autoscrolls: "bottom" follows
    # the stream (the reply's end stays in view); "top" pins the message to the
    # top of the viewport, like a user message, and lets it grow downward. A
    # reply that is one tall element — a feed of product cards — drops the
    # reader on its last card under "bottom".
    assistant_message_anchor: Literal["bottom", "top"] = "bottom"
    unsafe_allow_html: bool = False
    allow_thread_sharing: bool = False
    # Turn the "ask slot is busy" refusal into AskSlotBusyError instead of
    # a None return. Off by default: None is also what a timeout and an
    # empty answer produce, and existing apps branch on it.
    strict_ask_slot: bool = False


class HeaderLink(Settings):
    name: str
    url: str
    # Fold the link into the header's overflow menu on a narrow screen. A
    # header link with a live label (a balance) is the one an app wants left
    # in place, so this is opt-out rather than opt-in.
    collapse_on_mobile: bool = True
    icon_url: Optional[str] = None
    # Per-theme icon overrides; icon_url is the fallback for both themes.
    icon_url_light: Optional[str] = None
    icon_url_dark: Optional[str] = None
    # Render the icon through a CSS mask filled with the current text color,
    # so it follows the active theme. Requires a monochrome icon.
    icon_mask: bool = False
    display_name: Optional[str] = None
    # Only show the link to authenticated users.
    authenticated_only: bool = False
    target: Optional[Literal["_blank", "_self", "_parent", "_top"]] = None
    # Endpoint returning {"label": "..."} used as the button text. When set,
    # the label is fetched on mount, a click re-fetches it instead of
    # navigating, and `display_name` is shown until the first response.
    label_url: Optional[str] = None
    # Re-fetch the label every N seconds; None disables periodic refresh.
    label_refresh_interval: Optional[int] = None


class IdpShortcut(Settings):
    """A login button that skips the provider's own login page.

    Keycloak (and every other broker) can be told which identity provider to
    hand the browser to straight away -- ``kc_idp_hint=vkid`` and the user
    never sees the broker's own form. Which identity providers a deployment
    brokers is the deployment's business, so it is configuration: the engine
    knows how to pass a hint, not that VK exists.
    """

    # The path segment: ``/auth/oauth/<provider>/idp/<id>``.
    id: str
    # What the provider is told. Keycloak calls it ``kc_idp_hint``; the alias
    # is the one configured in the realm.
    hint: str
    # The button's text, verbatim. Not a translation key: the identity
    # provider's name is the same word in every language the fork ships, and
    # a deployment that wants otherwise writes what it wants.
    label: str
    icon_url: Optional[str] = None
    # Per-theme icon overrides; icon_url is the fallback for both themes.
    icon_url_light: Optional[str] = None
    icon_url_dark: Optional[str] = None


class AccountSection(Settings):
    """The account page's row in the user menu, and its heading.

    Absent means the row is not shown at all -- the same convention as
    ``mobile_notice``. What the page *contains* is not configured here: the
    application declares a ``msgspec.Struct`` with ``@cl.account`` and the
    form is derived from it.
    """

    enabled: bool = True
    # Empty falls back to the client's ``account.title`` translation, so a
    # deployment that has nothing special to call it gets the user's language
    # rather than an English word pinned in a TOML file.
    title: str = ""


class AppPage(Settings):
    """A page of the application's own, drawn inside the app's frame.

    The header and the left panel stay; the work area is the runtime element
    ``element`` (``public/elements/<element>.jsx``), rendered with no props --
    it fetches what it shows from the application's own routes. ``path`` is
    one segment (``tariffs`` -> ``/tariffs``); ``title`` is the header's
    caption while the page is open.
    """

    path: str
    element: str
    title: str = ""


class WalletSection(Settings):
    """The user's balance: a chip in the header and a block in the user menu.

    The engine knows nothing about money: what the balance is and how it is
    worded is the application's, answered by ``label_url`` -- the same
    "endpoint returns the words" contract as ``HeaderLink.label_url``, with
    room for a short form for the header, a tone for debt, and an optional
    plan line. Absent means neither the chip nor the block is drawn.
    """

    label_url: str
    # Re-fetch every N seconds; 0 turns periodic refresh off. Opening the
    # menu always re-fetches, so the number in the block is never stale.
    refresh_interval: int = 60
    # Where "top up" goes; None means the block has no button at all.
    topup_url: Optional[str] = None
    topup_target: Literal["_blank", "_self", "_parent", "_top"] = "_blank"
    # Empty falls back to the client's translation.
    topup_label: str = ""
    # The account sections (field names of the ``@cl.account`` Struct) the
    # chip opens as «Limits»: a popover, a bottom sheet on a phone, drawn by
    # the account's own form from the account's own page. Empty keeps the
    # chip a second way into the user menu. The page is read once, opened on
    # the first name (``?tab=``): the load hook must fill every named section
    # whatever the tab.
    sections: List[str] = []


class MobileNotice(Settings):
    """What a phone is told when the full application lives on a desktop.

    Text, link and mode are configuration rather than code: the fork ships
    the notice, each application decides whether it has anything a phone
    cannot do.
    """

    # Off by default. Nothing about a narrow screen means an app is degraded
    # there, and a pop-up no deployment asked for is a regression for every
    # app that never wanted one.
    enabled: bool = False
    # "dialog" blocks until dismissed; "toast" sits in a corner and does not.
    mode: Literal["dialog", "toast"] = "dialog"
    # Empty leaves the dialog without a heading; the client then shows the
    # text alone rather than an empty title row.
    title: str = ""
    text: str = "The full application is available on a computer."
    # By convention the desktop link carries `?device=pc`, which pins the
    # desktop layout for the tab, so following it does not bring the notice
    # straight back.
    link_url: str = "/?device=pc"
    link_label: str = "Open the full version"
    dismiss_label: str = "Stay here"
    # "session" is once per tab (sessionStorage), "once" once per browser
    # (localStorage), "always" every page load.
    frequency: Literal["session", "once", "always"] = "session"


# The built-in header buttons a narrow screen keeps; every other one folds
# into the header's overflow menu. What is left is what a phone actually
# needs: start a chat, pick a profile, reach the account.
DEFAULT_MOBILE_HEADER = ["new_chat", "chat_profiles", "user_nav"]


class UISettings(Settings):
    name: str
    description: str = ""
    cot: Literal["hidden", "tool_call", "full"] = "full"
    cot_display: Literal["list", "compact"] = "list"
    show_step_details: bool = True
    # The composer's way back to the chat a profile hand-off came from. Off
    # unless a deployment asks for it: on a phone the button competes for the
    # pill's single left slot, and an app without hand-offs has nothing to
    # return to. Off is also the only useful direction -- ``_overlay`` counts a
    # field as overridden when it differs from its class default, so a profile
    # can switch this on and could never switch a ``True`` one off.
    show_parent_thread_button: bool = False
    # Whether the welcome screen opens with a picture of itself -- the
    # profile's ``icon``, or the app logo when no profile names one. ``False``
    # means the screen starts with the profile's description instead: an app
    # whose heading already says who is talking does not need the face above
    # it repeating it. On by default, which fixes the direction a profile can
    # move it -- ``_overlay`` counts a field as set when it differs from its
    # class default, so a profile can hide the avatar and could never bring
    # one back that the base section turned off.
    welcome_avatar: bool = True
    # The application's ``name``, drawn as a wordmark at the left of the
    # header. Off unless a deployment asks: upstream's header opens with the
    # buttons, and a name repeated over every chat is a logo nobody asked for.
    # A phone shows it only if ``mobile_header`` lists "wordmark" -- there the
    # row is three buttons wide already.
    header_wordmark: bool = False
    # The tail of ``name`` the wordmark draws in the brand colour.
    wordmark_accent: Optional[str] = None
    # A runtime element (``public/elements/<name>.jsx``) that IS the welcome
    # screen: drawn above the composer with ``props.slot == "top"`` and under
    # it with ``"bottom"``, in place of the logo, the profile's description
    # and the starters. On a phone both halves stand above the composer,
    # which keeps its place at the foot of the screen. None keeps the
    # built-in screen.
    welcome_element: Optional[str] = None
    # Pages of the application's own (``AppPage``), each at ``/<path>``.
    pages: List[AppPage] = msgspec.field(default_factory=list)
    default_theme: Optional[Literal["light", "dark"]] = "dark"
    language: Optional[str] = None
    layout: Optional[Literal["default", "wide"]] = "default"
    default_sidebar_state: Optional[Literal["open", "closed", "hidden"]] = "open"
    confirm_new_chat: bool = True
    github: Optional[str] = None
    custom_css: Optional[str] = None
    custom_css_attributes: Optional[str] = ""
    custom_js: Optional[str] = None

    alert_style: Optional[Literal["classic", "modern"]] = "classic"
    custom_js_attributes: Optional[str] = "defer"
    login_page_image: Optional[str] = None
    login_page_image_filter: Optional[str] = None
    login_page_image_dark_filter: Optional[str] = None
    login_page_forgot_password_url: Optional[str] = None

    custom_meta_url: Optional[str] = None
    custom_meta_image_url: Optional[str] = None
    # The name under the icon once the app is installed. A home-screen
    # launcher gives a label roughly twelve characters before it truncates,
    # and ``name`` is written for a title bar, not for that budget -- this is
    # the short form the manifest uses instead when it is set.
    short_name: Optional[str] = None
    logo_file_url: Optional[str] = None
    default_avatar_file_url: Optional[str] = None
    avatar_size: Optional[int] = None
    header_links: Optional[List[HeaderLink]] = None
    # The login page's shortcut buttons, one per brokered identity provider.
    # Offered only by a provider that can take a hint at all
    # (``OAuthProvider.idp_hint_param``), so an app with a plain OAuth
    # provider configuring these sees nothing.
    idp_shortcuts: List[IdpShortcut] = msgspec.field(default_factory=list)
    # Built-in header buttons kept in the header on a narrow screen; the rest
    # move into the overflow menu. Known names: "new_chat", "chat_profiles",
    # "share", "readme", "api_keys", "theme", "user_nav", and "wordmark" --
    # the one entry with nothing behind the overflow button, so a phone draws
    # the wordmark only when this list names it. "theme" is drawn only for a
    # deployment without users: with one the theme is a row of the user menu.
    mobile_header: List[str] = msgspec.field(
        default_factory=lambda: list(DEFAULT_MOBILE_HEADER)
    )
    # The notice a phone gets about the desktop version; None means the
    # section is absent, which is the same as disabled.
    mobile_notice: Optional[MobileNotice] = None
    # The account page; None means the section is absent and the user menu
    # has no row for it.
    account: Optional[AccountSection] = None
    # The balance chip beside the avatar and its block in the user menu; None
    # means the application has no wallet to show.
    wallet: Optional[WalletSection] = None


@dataclass
class CodeSettings:
    """The callbacks the ``@cl.*`` decorators register.

    A dataclass rather than a Struct: it is filled in one attribute at a
    time as the app module imports, holds callables no codec has any
    business seeing, and is replaced wholesale on ``reload_config``.
    """

    # App action functions
    action_callbacks: Dict[str, Callable[["Action"], Any]] = field(default_factory=dict)

    # Module object loaded from the module_name
    module: Any = None

    # App life cycle callbacks
    on_app_startup: Optional[Callable[[], Union[Awaitable[None], None]]] = None
    on_app_shutdown: Optional[Callable[[], Union[Awaitable[None], None]]] = None

    # Session life cycle callbacks
    on_stop: Optional[Callable[[], Any]] = None
    on_chat_start: Optional[Callable[[], Any]] = None
    on_chat_end: Optional[Callable[[], Any]] = None
    on_chat_resume: Optional[Callable[["ThreadDict"], Any]] = None
    on_thread_ready: Optional[Callable[["ThreadDict"], Any]] = None
    on_message: Optional[Callable[["Message"], Any]] = None
    # The user chose an artifact whose panel tab is not open; see
    # ``callbacks.on_artifact_select``.
    on_artifact_select: Optional[Callable[["ArtifactAddress", str], Any]] = None
    set_chat_profiles: Optional[
        Callable[[Optional["User"], Optional["str"]], Awaitable[List["ChatProfile"]]]
    ] = None
    set_starters: Optional[
        Callable[[Optional["User"], Optional["str"]], Awaitable[List["Starter"]]]
    ] = None
    set_starter_categories: Optional[
        Callable[
            [Optional["User"], Optional["str"], Optional["str"]],
            Awaitable[List["StarterCategory"]],
        ]
    ] = None
    # The account page. The Struct is the type, the JSON Schema the client
    # renders, the validator a save runs through and the storage shape at
    # once; the two hooks let the app fill in and accept the values itself.
    # `on_account_load` is handed the stored Struct the request's own session
    # read and the section the page is drawn for, and what it returns is both
    # the page and the next stored value.
    account: Optional[Type[Struct]] = None
    on_account_load: Optional[
        Callable[[Optional["User"], Any, Optional[str]], Awaitable[Any]]
    ] = None
    on_account_update: Optional[
        Callable[[Optional["User"], Any], Awaitable[Optional[str]]]
    ] = None
    # The buttons `x-actions` puts on a card or a tab, by name. The engine
    # resolves the item's type from the account Struct and hands the hook a
    # converted instance; what it returns says what the page does next.
    account_actions: Dict[str, Callable[..., Any]] = field(default_factory=dict)
    # How many things on the account page the user has not seen. Pushed on
    # the socket, never polled, and handed the stored account Struct rather
    # than left to read the row itself -- see `account_badge.py`.
    on_account_badge: Optional[Callable[[Optional["User"], Any], Awaitable[int]]] = None
    # Auth callbacks
    password_auth_callback: Optional[
        Callable[[str, str], Awaitable[Optional["User"]]]
    ] = None
    oauth_callback: Optional[
        Callable[[str, str, Dict[str, str], "User"], Awaitable[Optional["User"]]]
    ] = None

    # Helpers
    author_rename: Optional[Callable[[str], Awaitable[str]]] = None


class ProjectSettings(Settings):
    # List of environment variables to be provided by each user to use the app. If empty, no environment variables will be asked to the user.
    user_env: Optional[List[str]] = None
    # Duration (in seconds) during which the session is saved when the connection is lost
    session_timeout: int = 300
    # Duration (in seconds) of the user session expiry
    user_session_timeout: int = 1296000  # 15 days
    # Whether to persist user environment variables (API keys) to the database
    persist_user_env: Optional[bool] = False
    # Whether to mask user environment variables (API keys) in the UI with password type
    mask_user_env: Optional[bool] = False
    # The line left in the thread when a session is torn down while a question
    # is still open. ``None`` takes the built-in wording
    # (``runner.DEFAULT_INTERRUPTED_ASK_MESSAGE``); ``""`` leaves no trace.
    # A server-side string, not a UI one: it becomes a persisted step, so the
    # deployment's own language belongs here and not in the client bundle.
    interrupted_ask_message: Optional[str] = None
    # The line the engine writes when the user presses Stop. ``None`` takes
    # the built-in wording (``runner.DEFAULT_STOP_MESSAGE``); ``""`` writes
    # nothing, for an application that says it itself in ``@cl.on_stop``.
    stop_message: Optional[str] = None


class AgentServerSettings(Settings):
    """``[agent_server]``: where the LangGraph Agent Server is and how it calls back.

    Read by ``chainlit.agent_server`` and nothing else. Every secret is named
    by the environment variable that holds it, never written here: this file
    is committed, and the deployment's ``.env`` is what changes between a
    laptop and production. An empty name means "no such secret", which is a
    refusal where the secret guards something -- the webhook route answers
    401 to everyone rather than to no one.
    """

    #: Base URL of the server. ``cl.AgentGraph(url=...)`` overrides it per graph.
    url: str = "http://localhost:2024"
    #: The variable holding the server's ``x-api-key``. Passed to the SDK
    #: explicitly, an empty value included: left to itself the SDK falls back
    #: to ``LANGSMITH_API_KEY``, which is the server's licence and not a
    #: password anybody should be sending.
    api_key_env: str = "LANGGRAPH_API_KEY"
    connect_timeout: float = 5.0
    #: Between two frames of a run's stream. The liveness watchdog asks the
    #: server long before this; it only bounds a socket nobody is reading.
    read_timeout: float = 600.0
    #: The absolute URL the *server* posts a finished run to. Empty: runs are
    #: created without a webhook, and a run whose reader died is finalized by
    #: the next resume of its thread instead.
    webhook_url: str = ""
    #: Where the plugin mounts the receiving route, e.g.
    #: ``/agent-server/webhook``. Empty (the default): no route at all.
    webhook_path: str = ""
    webhook_token_env: str = "AGENT_SERVER_WEBHOOK_TOKEN"
    #: The header the server sets from its ``langgraph.json`` ``webhooks.headers``.
    webhook_token_header: str = "X-Chainlit-Webhook-Token"
    #: The secret the run grant is signed with (``agent_server.grant``).
    grant_secret_env: str = "AGENT_SERVER_GRANT_SECRET"
    #: How long a grant stays valid: the longest run plus the server's retries.
    grant_ttl: float = 7200.0
    #: Liveness thresholds, seconds (``agent_server.liveness``).
    slow_after: float = 30.0
    stream_silence: float = 120.0
    silent_after: float = 300.0
    pending_stuck: float = 300.0
    #: Runs remembered per graph in ``__agent_runs``; older ones are dropped.
    runs_kept: int = 10
    #: How long a cold resume waits on the server before giving up on it for
    #: this resume. The thread opens either way.
    resume_timeout: float = 5.0


class ChainlitConfigOverrides(Settings):
    """What a chat profile changes in the config the UI is handed.

    Each section is the ordinary settings type, so an app writes
    ``UISettings(name="...")`` and only ``name`` overrides; see
    :meth:`ChainlitConfig.with_overrides` for what "only" means.
    """

    ui: Optional[UISettings] = None
    features: Optional[FeaturesSettings] = None
    project: Optional[ProjectSettings] = None


def _translation_stem(language: str, directories: Sequence[Path]) -> Optional[str]:
    """Which ``<stem>.json`` answers ``language``, by the fallback chain.

    Exact match, then the parent language (``es-419`` → ``es``), then a
    regional variant of a bare language (``da`` → ``da-DK``, the first in
    sorted order so the answer is stable), then ``en-US``. A file counts when
    either directory has it, so a language the package ships but the app
    never copied still resolves -- and the stem, not a path, is returned,
    because both directories are read for it afterwards.
    """
    parent = language.split("-")[0]

    def present(stem: str) -> bool:
        for directory in directories:
            file = directory / f"{stem}.json"
            if is_path_inside(file, directory) and file.is_file():
                return True
        return False

    if present(language):
        return language
    if present(parent):
        logger.warning(
            f"Translation file for {language} not found. Using parent translation {parent}."
        )
        return parent
    if language == parent:
        variants = sorted(
            {
                candidate.stem
                for directory in directories
                for candidate in directory.glob(f"{parent}-*.json")
                if is_path_inside(candidate, directory) and candidate.is_file()
            }
        )
        if variants:
            logger.info(
                f"Translation file for {language} not found. Using regional variant {variants[0]}."
            )
            return variants[0]
    if present("en-US"):
        logger.warning(
            f"Translation file for {language} not found. Using default translation en-US."
        )
        return "en-US"
    return None


def _merge_translation(into: Dict[str, Any], overlay: Mapping[str, Any]) -> None:
    """Lay ``overlay`` over ``into`` in place, section by section.

    Recursive on dicts and nothing else: a section the app rewrote keeps the
    keys it did not mention, and a string the app set wins over the package's.
    """
    for key, value in overlay.items():
        current = into.get(key)
        if isinstance(value, Mapping) and isinstance(current, dict):
            _merge_translation(current, value)
        elif isinstance(value, Mapping):
            into[key] = {}
            _merge_translation(into[key], value)
        else:
            into[key] = value


def _overlay(base: Struct, override: Struct) -> Struct:
    """``base`` with the fields ``override`` sets, recursing into sections.

    A field counts as set when it differs from its class default. Pydantic
    tracked which keyword arguments were passed; a Struct does not, and the
    override is built with the plain settings types, so the default is the
    only baseline there is. The hole this leaves -- overriding a field back
    to its own default is a no-op -- is accepted: a required field (a
    profile's ``name``) has no default and is always applied, and nested
    sections merge rather than replace, so ``SpontaneousFileUploadFeature(
    enabled=False)`` keeps the base ``accept`` and ``max_files``.
    """
    changes: Dict[str, Any] = {}
    for spec in structs.fields(type(override)):
        value = getattr(override, spec.name)
        if spec.default is not NODEFAULT:
            default = spec.default
        elif spec.default_factory is not NODEFAULT:
            default = spec.default_factory()
        else:
            default = NODEFAULT
        if default is not NODEFAULT and value == default:
            continue
        current = getattr(base, spec.name)
        if isinstance(value, Struct) and isinstance(current, Struct):
            value = _overlay(current, value)
        changes[spec.name] = value
    return structs.replace(base, **changes)


class ChainlitConfig:
    """The whole runtime configuration, one instance per process.

    The TOML sections are decoded once by :func:`load_config`; ``run`` is
    written by the CLI and ``code`` by the decorators as the app imports.
    """

    __slots__ = ("agent_server", "code", "features", "project", "root", "run", "ui")

    def __init__(
        self,
        *,
        features: FeaturesSettings,
        ui: UISettings,
        project: ProjectSettings,
        code: Optional[CodeSettings] = None,
        run: Optional[RunSettings] = None,
        root: str = APP_ROOT,
        agent_server: Optional[AgentServerSettings] = None,
    ) -> None:
        self.root = root
        self.agent_server = (
            agent_server if agent_server is not None else AgentServerSettings()
        )
        self.run = run if run is not None else RunSettings()
        self.features = features
        self.ui = ui
        self.project = project
        self.code = code if code is not None else CodeSettings()

    def load_translation(self, language: str) -> Dict[str, Any]:
        """The UI strings for ``language``: the package's file, with the app's
        copy laid over it.

        Two directories, one answer. ``init_config`` copies every packaged
        translation into ``.chainlit/translations/`` once, and that copy used
        to be the only file ever read -- so a key added to the package by a
        later release never reached a deployment that had been initialised
        before it, and the client drew ``...`` where the string should be
        (seen on 20.09.2026 with the account dialog's own keys). The package
        file is the base and the copy an overlay: a string the app changed
        stays changed, a string the app never saw arrives with the wheel.

        The fallback chain (exact, parent language, regional variant,
        ``en-US``) picks one file name for both directories, so the two halves
        are always the same language.
        """
        stem = _translation_stem(
            language, (Path(config_translation_dir), Path(TRANSLATIONS_DIR))
        )
        if stem is None:
            return {}
        merged: Dict[str, Any] = {}
        for directory in (Path(TRANSLATIONS_DIR), Path(config_translation_dir)):
            file = directory / f"{stem}.json"
            if is_path_inside(file, directory) and file.is_file():
                _merge_translation(merged, json.loads(file.read_text(encoding="utf-8")))
        return merged

    def with_overrides(
        self, overrides: Optional[ChainlitConfigOverrides]
    ) -> "ChainlitConfig":
        """A copy with a profile's overrides applied; ``self`` is untouched.

        ``code`` and ``run`` are shared, not copied: the callbacks and the
        command line are per process, not per profile.
        """
        if overrides is None:
            return self
        sections: Dict[str, Any] = {}
        for name in ("ui", "features", "project"):
            patch = getattr(overrides, name)
            current = getattr(self, name)
            sections[name] = _overlay(current, patch) if patch else current
        return ChainlitConfig(
            root=self.root,
            run=self.run,
            code=self.code,
            agent_server=self.agent_server,
            **sections,
        )


def init_config(log: bool = False):
    """Initialize the configuration file if it doesn't exist."""
    if not os.path.exists(config_file):
        os.makedirs(config_dir, exist_ok=True)
        with open(config_file, "w", encoding="utf-8") as f:
            f.write(DEFAULT_CONFIG_STR)
            logger.info(f"Created default config file at {config_file}")
    elif log:
        logger.info(f"Config file already exists at {config_file}")

    if not os.path.exists(config_translation_dir):
        os.makedirs(config_translation_dir, exist_ok=True)
        logger.info(
            f"Created default translation directory at {config_translation_dir}"
        )

    for file in os.listdir(TRANSLATIONS_DIR):
        if file.endswith(".json"):
            dst = os.path.join(config_translation_dir, file)
            if not os.path.exists(dst):
                src = os.path.join(TRANSLATIONS_DIR, file)
                with open(src, encoding="utf-8") as f:
                    translation = json.load(f)
                    with open(dst, "w", encoding="utf-8") as f:
                        json.dump(translation, f, indent=4)
                        logger.info(f"Created default translation file at {dst}")


def load_module(target: str, force_refresh: bool = False):
    """Load the specified module."""

    # Get the target's directory
    target_dir = os.path.dirname(os.path.abspath(target))

    # Add the target's directory to the Python path
    sys.path.insert(0, target_dir)

    if force_refresh:
        # Get current site packages dirs
        site_package_dirs = site.getsitepackages()

        # Clear the modules related to the app from sys.modules
        for module_name, module in list(sys.modules.items()):
            if (
                hasattr(module, "__file__")
                and module.__file__
                and module.__file__.startswith(target_dir)
                and not any(module.__file__.startswith(p) for p in site_package_dirs)
            ):
                sys.modules.pop(module_name, None)

    spec = util.spec_from_file_location(target, target)
    if not spec or not spec.loader:
        sys.path.pop(0)
        return

    module = util.module_from_spec(spec)
    if not module:
        sys.path.pop(0)
        return

    spec.loader.exec_module(module)

    sys.modules[target] = module

    # Remove the target's directory from the Python path
    sys.path.pop(0)


#: The only tables ``config.toml`` may carry. A top-level name outside this
#: set is refused here rather than by a Struct, because nothing decodes it:
#: ``decode_settings`` reaches for five tables by name and would walk past a
#: sixth without a word.
KNOWN_TABLES = frozenset({"project", "features", "UI", "meta", "agent_server"})


def decode_settings(toml_dict: Dict[str, Any]) -> Dict[str, Any]:
    """The sections of a parsed ``config.toml``, as the settings types.

    Separate from :func:`load_settings` so a config can be checked without a
    file on disk. A key no section declares, a wrong type and a literal
    outside its choices all raise, naming the key: a config file whose keys
    are half-read is a config file nobody can reason about, and the deleted
    half is always the interesting one.
    """
    unknown = sorted(set(toml_dict) - KNOWN_TABLES)
    if unknown:
        raise ValueError(
            f"Unknown table(s) in '{config_file}': {', '.join(unknown)}. "
            f"Known tables: {', '.join(sorted(KNOWN_TABLES))}."
        )

    project_config = dict(toml_dict.get("project", {}))
    features_config = toml_dict.get("features", {})
    ui_config = toml_dict.get("UI", {})
    agent_server_config = toml_dict.get("agent_server", {})
    meta = toml_dict.get("meta")

    if not meta or meta.get("generated_by") <= "0.3.0":
        raise ValueError(
            f"Your config file '{config_file}' is outdated. Please delete it and restart the app to regenerate it."
        )

    return {
        "features": msgspec.convert(features_config, type=FeaturesSettings),
        "ui": msgspec.convert(ui_config, type=UISettings),
        "project": msgspec.convert(project_config, type=ProjectSettings),
        "agent_server": msgspec.convert(agent_server_config, type=AgentServerSettings),
        "code": CodeSettings(),
    }


def load_settings() -> Dict[str, Any]:
    """The TOML sections of ``config_file``, decoded and validated."""
    with open(config_file, "rb") as f:
        toml_dict = tomllib.load(f)
    return decode_settings(toml_dict)


def reload_config():
    """Reload the configuration from the config file.

    Everything but ``run.module_name`` starts over: the watcher re-imports
    the app module right after, which re-registers ``code``, and it needs
    the module name to do so.
    """
    global config
    if config is None:
        return

    original_module_name = config.run.module_name if config.run else None

    new_cfg = ChainlitConfig(**load_settings())
    config.root = new_cfg.root
    config.run = new_cfg.run
    config.features = new_cfg.features
    config.ui = new_cfg.ui
    config.agent_server = new_cfg.agent_server

    if original_module_name and config.run:
        config.run.module_name = original_module_name
    config.project = new_cfg.project
    config.code = new_cfg.code


def load_config():
    """Load the configuration from the config file."""
    init_config()
    settings = load_settings()
    return ChainlitConfig(**settings)


def lint_translations():
    # Load the ground truth (en-US.json file from chainlit source code)
    src = os.path.join(TRANSLATIONS_DIR, "en-US.json")
    with open(src, encoding="utf-8") as f:
        truth = json.load(f)

        # Find the local app translations
        for file in os.listdir(config_translation_dir):
            if file.endswith(".json"):
                # Load the translation file
                to_lint = os.path.join(config_translation_dir, file)
                with open(to_lint, encoding="utf-8") as f2:
                    translation = json.load(f2)

                    # Lint the translation file
                    lint_translation_json(file, truth, translation)


config = load_config()
