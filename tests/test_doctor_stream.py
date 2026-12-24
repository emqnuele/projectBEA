"""What `bea --doctor` says about the skills a stream runs on.

Twitch, Google, YouTube and Telegram are a server on this machine that answers
the way they do. What is pinned is that each cause gets its own sentence, that a
network that is out never blames a token, and that no secret is ever printed.
"""

import asyncio
import json
from types import SimpleNamespace

import numpy as np
import pytest
import requests
import telegram
from aiohttp import web

from src.core.config import BrainConfig
from src.core.skills.director import helix
from src.core.skills.youtube import api, live
from src.setup import doctor
from src.setup.doctor import (
    CHECKS,
    check_director,
    check_ears,
    check_keys,
    check_telegram,
    check_twitch,
    check_voice,
    check_youtube,
    diagnose,
    passed,
)

SECRET = "s3cret-that-is-never-printed"
STREAM = "abcdefghijk"
DAY = 86400
SKILL_CHECKS = {"twitch": check_twitch, "youtube": check_youtube,
                "director": check_director, "telegram": check_telegram}


def config(**kwargs) -> BrainConfig:
    settings = BrainConfig()
    for key, value in kwargs.items():
        setattr(settings, key, value)
    return settings


def with_skill(name, enabled=True, **block) -> BrainConfig:
    settings = config()
    settings.skills[name] = {**settings.skills[name], "enabled": enabled, **block}
    return settings


class Services:
    """All four of them, with what they were asked."""

    def __init__(self):
        self.calls = []
        self.status = 200
        self.login, self.kind, self.expires = "bea_bot", "affiliate", 60 * DAY
        self.scopes = ["chat:read", "chat:edit", helix.CLIPS, helix.POLLS, helix.PREDICTIONS]
        self.google, self.google_status = {"access_token": "t", "expires_in": 3600}, 200
        self.on_air, self.chat, self.channel_status = False, True, 200
        self.hangs = False

    async def answer(self, request):
        self.calls.append((request.method, request.path))
        if self.hangs:
            await asyncio.sleep(30)
        path = request.path
        if path.startswith("/bot"):
            if self.status != 200:
                return web.json_response({"ok": False, "description": "no"}, status=self.status)
            return web.json_response({"ok": True, "result": {
                "id": 1, "is_bot": True, "first_name": "Bea", "username": "bea_bot"}})
        if path == "/token":
            return web.json_response(self.google, status=self.google_status)
        if path.endswith("/live"):
            details = {"videoId": STREAM, "isLive": True} if self.on_air else {}
            return self._page("ytInitialPlayerResponse", {"videoDetails": details},
                              self.channel_status)
        if path == "/live_chat":
            return self._page("ytInitialData", {"contents": {"liveChatRenderer": {
                "continuations": [{}]}} if self.chat else {}}, 200)
        if self.status != 200:
            return web.json_response({"message": "no"}, status=self.status)
        if path == "/validate":
            return web.json_response({"client_id": "app", "login": self.login, "user_id": "7",
                                      "scopes": self.scopes, "expires_in": self.expires})
        return web.json_response({"data": [{"id": "7", "broadcaster_type": self.kind}]})

    @staticmethod
    def _page(name, data, status):
        return web.Response(text=f"<script>var {name} = {json.dumps(data)};</script>",
                            status=status, content_type="text/html")


def point_at(monkeypatch, base):
    Helix, ChatWriter, LiveChat, Bot = helix.Helix, api.ChatWriter, live.LiveChat, telegram.Bot
    monkeypatch.setattr(helix, "Helix", lambda token: Helix(
        token, api_url=base, validate_url=f"{base}/validate"))
    monkeypatch.setattr(api, "ChatWriter", lambda *who: ChatWriter(
        *who, token_url=f"{base}/token", api_url=base))
    monkeypatch.setattr(live, "LiveChat", lambda target, on_item: LiveChat(
        target, on_item, site=base))
    monkeypatch.setattr(telegram, "Bot", lambda token: Bot(token, base_url=f"{base}/bot"))


@pytest.fixture(autouse=True)
def nothing_set(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    for name in ("TWITCH_OAUTH_TOKEN", "TWITCH_BROADCASTER_TOKEN", "TELEGRAM_TOKEN",
                 "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
async def services(monkeypatch):
    fake = Services()
    app = web.Application()
    app.router.add_route("*", "/{path:.*}", fake.answer)
    runner = web.AppRunner(app, shutdown_timeout=0.1)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 0).start()
    point_at(monkeypatch, f"http://127.0.0.1:{runner.addresses[0][1]}")
    yield fake
    await runner.cleanup()


@pytest.fixture
def no_network(monkeypatch, unused_tcp_port):
    point_at(monkeypatch, f"http://127.0.0.1:{unused_tcp_port}")


def trouble(found, *words):
    """A finding that names these, blocks nothing, says what to do and tells no secret."""
    assert not found.ok and not found.stops and found.fix
    for word in words:
        assert word in found.detail + found.fix, found
    assert SECRET not in repr(found)


# what a working setup of each has in its block
SET_UP = {
    "twitch": {"channel": "bea", "nick": "bea_bot", "oauth_token": SECRET},
    "youtube": {"channel": "@bea", "client_id": "id", "client_secret": SECRET,
                "refresh_token": SECRET},
    "director": {"broadcaster_token": SECRET, "scenes": ["Game"]},
    "telegram": {"token": SECRET},
}


# --- the same for all four ----------------------------------------------------


@pytest.mark.parametrize("name", SKILL_CHECKS)
async def test_a_skill_nobody_turned_on_is_not_asked_about(services, name):
    found = await SKILL_CHECKS[name](with_skill(name, enabled=False, **SET_UP[name]))
    assert found.ok and services.calls == []


@pytest.mark.parametrize("name, says", [("twitch", "bea_bot"), ("youtube", "can write"),
                                        ("director", "polls, predictions, clips"),
                                        ("telegram", "@bea_bot")])
async def test_a_skill_that_is_set_up_passes(services, name, says):
    found = await SKILL_CHECKS[name](with_skill(name, **SET_UP[name]))
    assert found.ok and says in found.detail


@pytest.mark.parametrize("name", SKILL_CHECKS)
async def test_a_network_that_is_out_does_not_blame_the_token(no_network, name):
    found = await SKILL_CHECKS[name](with_skill(name, **SET_UP[name]))
    trouble(found, "did not answer", "network")
    assert "refused" not in found.detail


@pytest.mark.parametrize("name", SKILL_CHECKS)
async def test_a_service_that_hangs_is_not_waited_for(services, monkeypatch, name):
    services.hangs = True
    monkeypatch.setattr(doctor, "SERVICE_TIMEOUT", 0.1)
    trouble(await SKILL_CHECKS[name](with_skill(name, **SET_UP[name])), "did not answer")


@pytest.mark.parametrize("name, variable", [("twitch", "TWITCH_OAUTH_TOKEN"),
                                            ("director", "TWITCH_BROADCASTER_TOKEN"),
                                            ("telegram", "TELEGRAM_TOKEN")])
async def test_a_refused_token_is_named_by_its_variable(services, name, variable):
    services.status = 401
    trouble(await SKILL_CHECKS[name](with_skill(name, **SET_UP[name])), "refused", variable)


async def test_only_questions_are_ever_asked(services):
    """A check that wrote in a chat or opened a poll would do it on air."""
    services.on_air = True
    for name, check in SKILL_CHECKS.items():
        assert (await check(with_skill(name, **SET_UP[name]))).ok
    # telegram and google take their questions as a post
    assert {path.rpartition("/")[2] for how, path in services.calls if how != "GET"} \
        == {"getMe", "token"}


# --- twitch -------------------------------------------------------------------


@pytest.mark.parametrize("channel", ["", "https://twitch.tv/bea"])
async def test_a_twitch_channel_she_could_not_join_is_named(services, channel):
    trouble(await check_twitch(with_skill("twitch", channel=channel)), "channel")


async def test_reading_twitch_needs_no_token(services):
    found = await check_twitch(with_skill("twitch", channel="#Bea"))
    assert found.ok and "only to read" in found.detail and services.calls == []


@pytest.mark.parametrize("nick", ["", "somebody"])
async def test_a_token_of_another_account_says_whose_it_is(services, nick):
    trouble(await check_twitch(with_skill("twitch", channel="bea", nick=nick, oauth_token=SECRET)),
            "bea_bot", "nick")


async def test_a_token_that_cannot_write_in_chat_says_what_it_lacks(services):
    services.scopes = ["chat:read"]
    trouble(await check_twitch(with_skill("twitch", **SET_UP["twitch"])), "without chat:edit")


async def test_twitch_being_down_is_not_a_refused_token(services):
    services.status = 503
    found = await check_twitch(with_skill("twitch", **SET_UP["twitch"]))
    trouble(found, "503")
    assert "refused" not in found.detail


async def test_the_token_is_read_from_the_environment_too(services, monkeypatch):
    monkeypatch.setenv("TWITCH_OAUTH_TOKEN", SECRET)
    found = await check_twitch(with_skill("twitch", channel="bea", nick="bea_bot"))
    assert found.ok and "writing as bea_bot" in found.detail


# --- youtube ------------------------------------------------------------------


async def test_a_channel_that_is_not_live_is_fine(services):
    found = await check_youtube(with_skill("youtube", channel="@bea"))
    assert found.ok and "not live right now" in found.detail


async def test_a_channel_that_is_live_says_so(services):
    services.on_air = True
    found = await check_youtube(with_skill("youtube", channel="@bea"))
    assert found.ok and "is live" in found.detail


@pytest.mark.parametrize("channel", ["", "two words"])
async def test_a_youtube_channel_that_is_not_one_is_named(services, channel):
    trouble(await check_youtube(with_skill("youtube", channel=channel)), "channel")
    assert services.calls == []


async def test_a_channel_nobody_has_is_named(services):
    services.channel_status = 404
    trouble(await check_youtube(with_skill("youtube", channel="@bea")), "no channel @bea")


async def test_a_link_to_a_stream_that_is_over_says_it_is_good_for_one(services):
    services.chat = False
    trouble(await check_youtube(with_skill("youtube", channel=f"https://youtu.be/{STREAM}")),
            "no chat to read", "one stream only")


async def test_being_turned_away_by_youtube_is_not_a_missing_channel(services):
    services.channel_status = 429
    trouble(await check_youtube(with_skill("youtube", channel="@bea")), "429", "later")


@pytest.mark.parametrize("name, variable", [("client_id", "client_id"),
                                            ("client_secret", "YOUTUBE_CLIENT_SECRET"),
                                            ("refresh_token", "YOUTUBE_REFRESH_TOKEN")])
async def test_half_an_account_names_the_missing_half(services, name, variable):
    found = await check_youtube(with_skill("youtube", **{**SET_UP["youtube"], name: ""}))
    trouble(found)
    assert variable in found.detail


@pytest.mark.parametrize("answer, says", [
    ({"error": "invalid_grant"}, "YOUTUBE_REFRESH_TOKEN"),
    ({"error": "invalid_client"}, "YOUTUBE_CLIENT_SECRET"),
    ({"access_token": "t", "scope": "openid"}, "without the youtube scope")])
async def test_an_account_google_refuses_says_which_part_to_replace(services, answer, says):
    services.google = answer
    services.google_status = 400 if "error" in answer else 200
    trouble(await check_youtube(with_skill("youtube", **SET_UP["youtube"])), "refused", says)


# --- the director -------------------------------------------------------------


async def test_without_a_token_it_says_what_obs_still_does(services):
    found = await check_director(with_skill("director", scenes=["Game"]))
    trouble(found, "TWITCH_BROADCASTER_TOKEN", "OBS", "changes scene", "replay buffer")


async def test_with_no_scene_chosen_it_does_not_say_she_changes_scene(services):
    found = await check_director(with_skill("director", scenes=[]))
    trouble(found, "TWITCH_BROADCASTER_TOKEN", "replay buffer")
    assert "changes scene" not in found.fix


@pytest.mark.parametrize("token", [{}, {"broadcaster_token": SECRET}])
async def test_no_scene_chosen_is_said_once_the_rest_is_fine(services, token):
    block = {"polls": False, "predictions": False, **token}
    trouble(await check_director(with_skill("director", scenes=[], **block)),
            "no scene is chosen", "Settings, Director")
    assert (await check_director(with_skill("director", scenes=["Game"], **block))).ok
    assert (await check_director(with_skill("director", switch_scenes=False, **block))).ok


async def test_no_token_is_fine_when_nothing_on_needs_one(services):
    found = await check_director(with_skill("director", polls=False, predictions=False, scenes=["Game"]))
    assert found.ok and "OBS" in found.detail


async def test_a_missing_permission_is_named_with_what_it_costs(services):
    services.scopes = [helix.CLIPS, helix.PREDICTIONS]
    trouble(await check_director(with_skill("director", **SET_UP["director"])),
            helix.POLLS, "polls will not work")


async def test_a_permission_for_something_switched_off_is_not_missed(services):
    services.scopes = [helix.CLIPS, helix.PREDICTIONS]
    assert (await check_director(with_skill("director", polls=False, **SET_UP["director"]))).ok


@pytest.mark.parametrize("left, says", [(3 * DAY, "3 day(s)"), (3600, "less than a day")])
async def test_a_token_about_to_expire_is_told_in_time(services, left, says):
    services.expires = left
    trouble(await check_director(with_skill("director", **SET_UP["director"])), says)


async def test_a_channel_twitch_gives_no_polls_to_is_told(services):
    services.kind = ""
    trouble(await check_director(with_skill("director", **SET_UP["director"])), "affiliate")
    assert (await check_director(with_skill("director", polls=False, predictions=False,
                                            **SET_UP["director"]))).ok


# --- telegram -----------------------------------------------------------------


async def test_the_telegram_bot_cannot_log_in_without_a_token(services):
    trouble(await check_telegram(with_skill("telegram")), "TELEGRAM_TOKEN", "BotFather")


# --- the engines that are rented ----------------------------------------------


VOICES = {"elevenlabs": "elevenlabs_key", "cartesia": "cartesia_key",
          "deepgram": "deepgram_key", "gemini": "google_key"}
EARS = {"openai": "openai_key", "deepgram": "deepgram_key", "elevenlabs": "elevenlabs_key",
        "mistral": "mistral_key"}
MIND = {"models": {"mind": ["groq:a/model"], "background": []}, "groq_key": "k"}


@pytest.mark.parametrize("field, engines", [("tts_provider", VOICES), ("stt_provider", EARS)])
async def test_a_rented_engine_with_no_key_names_the_variable(field, engines):
    for name, key in engines.items():
        settings = config(**{**MIND, "stt_provider": "", field: name, key: None})
        found = await check_keys(settings)
        assert found.stops and doctor.SECRET_ENV_VARS[key] in found.fix
        setattr(settings, key, "k")
        assert (await check_keys(settings)).ok


async def test_a_voice_that_is_off_needs_no_key():
    settings = config(**MIND, stt_provider="", tts_provider="cartesia", cartesia_key=None)
    settings.skills["speak"] = {**settings.skills["speak"], "enabled": False}
    assert (await check_keys(settings)).ok


async def test_a_backup_that_could_not_step_in_is_only_a_warning():
    settings = config(**MIND, stt_provider="groq", mistral_key=None, cartesia_key=None)
    settings.voice["backup"], settings.hearing["backup"] = "cartesia", "mistral"
    found = await check_keys(settings)
    assert not found.ok and not found.stops
    assert "CARTESIA_API_KEY" in found.fix and "MISTRAL_API_KEY" in found.fix


ANSWERS = [
    ((401, f"bad key {SECRET}"), "refused the key"),
    ((400, "API key not valid"), "refused the key"),
    ((401, '{"status": "quota_exceeded"}'), "out of credit"),
    ((429, "slow down"), "over its limit"),
    ((404, "no such voice"), "no such voice"),
    (requests.ConnectionError("HTTPSConnectionPool(host='x'): Max retries exceeded"), "network"),
]


def answering(monkeypatch, answer):
    def post(self, url, **request):
        if isinstance(answer, Exception):
            raise answer
        return Answer(*answer)
    monkeypatch.setattr(requests.Session, "post", post)


class Answer(SimpleNamespace):
    def __init__(self, status, text):
        super().__init__(status_code=status, text=text)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.mark.parametrize("answer, says", ANSWERS)
async def test_a_silent_voice_says_why(monkeypatch, answer, says):
    answering(monkeypatch, answer)
    found = await check_voice(config(tts_provider="deepgram", deepgram_key=SECRET))
    assert found.stops and says in found.detail and "DEEPGRAM_API_KEY" in found.fix
    assert SECRET not in repr(found)


class Voice:
    async def generate_audio(self, text):
        return np.zeros(2400, dtype=np.float32), 24000


@pytest.mark.parametrize("answer, says", ANSWERS)
async def test_deaf_ears_say_why(monkeypatch, answer, says):
    answering(monkeypatch, answer)
    monkeypatch.setattr("src.modules.tts.factory.build_tts", lambda settings: Voice())
    found = await check_ears(config(stt_provider="mistral", mistral_key=SECRET))
    assert found.stops and says in found.detail and "MISTRAL_API_KEY" in found.fix
    assert SECRET not in repr(found)


async def test_a_backup_that_speaks_does_not_hide_a_refused_key(monkeypatch):
    spoke = Voice()
    spoke.engine = SimpleNamespace(last_error="401: bad key")
    monkeypatch.setattr("src.modules.tts.factory.build_tts", lambda settings: spoke)
    found = await check_voice(config(tts_provider="deepgram", deepgram_key="k"))
    assert not found.ok and not found.stops
    assert "refused the key" in found.detail and "backup" in found.detail


async def test_a_backup_that_hears_does_not_hide_a_refused_key(monkeypatch):
    ears = SimpleNamespace(engine=SimpleNamespace(last_error="401: bad key"),
                           transcribe=lambda path, language=None: doctor.TEST_LINE)
    monkeypatch.setattr("src.modules.tts.factory.build_tts", lambda settings: Voice())
    monkeypatch.setattr("src.modules.STT.factory.build_stt", lambda settings: ears)
    found = await check_ears(config(stt_provider="mistral", mistral_key="k"))
    assert not found.ok and not found.stops and "refused the key" in found.detail
    # a local one that moved to the cpu keeps the reason, and hears
    assert (await check_ears(config(stt_provider="faster_whisper"))).ok


# --- the whole run ------------------------------------------------------------


async def test_a_secret_quoted_back_by_anybody_is_starred(monkeypatch):
    async def quotes(settings):
        return passed(f"the provider said {SECRET}")

    async def explodes(settings):
        raise RuntimeError(f"no such thing as {SECRET}")

    monkeypatch.setitem(doctor.__dict__, "CHECKS", [("one", quotes), ("two", explodes)])
    found = await diagnose(config(openai_key=SECRET))
    assert len(found) == 2 and SECRET not in repr(found)


def test_every_stream_skill_is_in_the_run():
    assert set(SKILL_CHECKS.values()) <= {check for _title, check in CHECKS}
