"""YouTube as somewhere she is: what reaches her, and what she writes back."""

import pytest
from aiohttp import web

from src.core.perception.bus import PerceptionBus
from src.core.skills.youtube import parse
from src.core.skills.youtube.api import REST_SECONDS, ChatWriter
from src.core.skills.youtube.surface import YouTubeSkill
from src.utils.rate_limit import SlidingWindow
from tests.test_send_limits import _humanizer

VIDEO = "aaaaaaaaaaa"


class Config:
    def __init__(self, **youtube):
        self.skills = {"youtube": {"enabled": True, "channel": "@bea", **youtube}}
        self.attention = {}


class FakeLive:
    video = VIDEO


class FakeWriter:
    def __init__(self, works=True):
        self.said, self.ready, self.works = [], True, works

    async def say(self, video, text):
        self.said.append(text)
        return self.works


@pytest.fixture(autouse=True)
def no_account(monkeypatch):
    for name in ("YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN"):
        monkeypatch.delenv(name, raising=False)


def skill(writer=None, **youtube) -> YouTubeSkill:
    s = YouTubeSkill(Config(**youtube), bus=PerceptionBus(window=0.0), expression=None)
    s.initialize()
    s.live, s.writer, s.active = FakeLive(), writer, True
    s.humanizer = _humanizer(s.message_limit)
    return s


def item(kind=parse.TEXT, text="hi", name="anna", **more) -> parse.Item:
    return parse.Item(kind=kind, id=more.pop("id", f"{name}-{text}"), name=name, text=text,
                      author_id=more.pop("author_id", f"UC{name}"), **more)


# --- what reaches her ----------------------------------------------------------


async def test_a_line_is_texture_from_somebody_she_can_remember():
    s = skill()
    await s._on_item(item(text="nice game", member=True))
    (p,) = s.bus.drain_nowait()
    assert p.author.identity == "youtube:UCanna"
    assert p.content == "[anna] nice game"
    assert p.salience == 0.4
    assert p.meta["conversation_key"] == f"youtube:{VIDEO}"
    assert "1 messages in the last minute" in s.live_state()


async def test_a_super_chat_is_a_donation_that_always_reaches_her():
    s = skill()
    await s._on_item(item(parse.SUPERCHAT, "sing!", paid="€5.00", units=5.0))
    (p,) = s.bus.drain_nowait()
    assert p.content == '[superchat] anna sent a super chat of €5.00 and said: "sing!"'
    assert p.meta["addressed"] == "superchat"
    assert p.author.extra["amount"] == 5.0


@pytest.mark.parametrize("kind, setting", [
    (parse.RAID, "announce_raids"), (parse.MEMBER, "announce_members"),
    (parse.MILESTONE, "announce_members"), (parse.GIFTED, "announce_members")])
async def test_arrivals_can_be_turned_down(kind, setting):
    for wanted in (True, False):
        s = skill(**{setting: wanted})
        await s._on_item(item(kind, ""))
        assert len(s.bus.drain_nowait()) == int(wanted)


async def test_an_unsigned_gift_goes_to_whoever_has_that_name():
    s = skill()
    await s._on_item(item(text="hello"))
    await s._on_item(item(parse.GIFT, "sent Treat", author_id=""))
    assert [p.author.identity for p in s.bus.drain_nowait()] == ["youtube:UCanna"] * 2


# --- what she writes -----------------------------------------------------------


async def test_her_own_line_does_not_come_back_as_somebody_talking():
    s = skill(FakeWriter())
    assert await s.deliver(VIDEO, "hello   everybody") == ["hello everybody"]
    await s._on_item(item(text="hello everybody", name="bea"))
    assert s.bus.drain_nowait() == []
    # only the once: a viewer repeating it is a viewer
    await s._on_item(item(text="hello everybody"))
    assert len(s.bus.drain_nowait()) == 1


async def test_a_line_that_never_went_out_silences_nobody():
    s = skill(FakeWriter(works=False))
    assert not await s.deliver(VIDEO, "hello")
    await s._on_item(item(text="hello"))
    assert len(s.bus.drain_nowait()) == 1


async def test_answering_somebody_names_them():
    s = skill(FakeWriter())
    await s._on_item(item(text="how old are you", id="m1"))
    await s.deliver(VIDEO, "two!", reply_to="m1")
    await s.deliver(VIDEO, "@Anna I told you", reply_to="m1")
    assert s.writer.said == ["@anna two!", "@Anna I told you"]


async def test_two_lines_of_hers_cost_one_message():
    s = skill(FakeWriter())
    await s.deliver(VIDEO, "first\nsecond")
    assert s.writer.said == ["first second"]
    assert s.message_count("first\nsecond") == 1


async def test_a_youtube_line_never_exceeds_two_hundred_characters():
    s = skill(FakeWriter())
    await s.deliver(VIDEO, "word " * 90)
    assert s.writer.said and all(len(line) <= 200 for line in s.writer.said)


async def test_past_the_limit_a_line_is_dropped_and_not_claimed():
    s = skill(FakeWriter())
    s.limiter = SlidingWindow(limit=1, per_seconds=30, clock=lambda: 0.0)
    assert await s.send_text(VIDEO, "one")
    assert not await s.send_text(VIDEO, "two")
    assert s.writer.said == ["one"]


def test_without_an_account_she_is_told_about_the_chat_and_not_about_writing():
    assert "What you write there" not in skill().context_section
    assert not skill().can_write
    assert "What you write there" in skill(FakeWriter()).context_section


def test_the_account_is_read_from_the_environment(monkeypatch):
    s = skill(client_id="id")
    monkeypatch.setenv("YOUTUBE_CLIENT_SECRET", "secret")
    assert not s.can_write
    monkeypatch.setenv("YOUTUBE_REFRESH_TOKEN", "refresh")
    assert s.can_write


@pytest.mark.parametrize("channel", ["", "not a channel"])
async def test_a_channel_nobody_could_find_does_not_start(channel):
    s = YouTubeSkill(Config(channel=channel), bus=PerceptionBus(window=0.0), expression=None)
    s.initialize()
    await s.start()
    assert not s.active and s.live is None


# --- google ---------------------------------------------------------------------


class FakeGoogle:
    def __init__(self):
        self.tokens = 0
        self.lookups = 0
        self.said = []
        self.refuse = []        # (status, reason), one per message
        self.token_error = ""
        self.live_chat = "chat1"

    async def token(self, request):
        form = await request.post()
        assert form["grant_type"] == "refresh_token"
        if self.token_error:
            return web.json_response({"error": self.token_error}, status=400)
        self.tokens += 1
        return web.json_response({"access_token": f"t{self.tokens}", "expires_in": 3600})

    async def videos(self, request):
        self.lookups += 1
        details = {"activeLiveChatId": self.live_chat} if self.live_chat else {}
        return web.json_response({"items": [{"liveStreamingDetails": details}]})

    async def insert(self, request):
        body = (await request.json())["snippet"]
        if self.refuse:
            status, reason = self.refuse.pop(0)
            return web.json_response({"error": {"message": "no", "errors": [{"reason": reason}]}},
                                     status=status)
        self.said.append((request.headers["Authorization"], body["liveChatId"],
                          body["textMessageDetails"]["messageText"]))
        return web.json_response({"id": "x"})


@pytest.fixture
async def google():
    fake = FakeGoogle()
    app = web.Application()
    app.router.add_post("/token", fake.token)
    app.router.add_get("/videos", fake.videos)
    app.router.add_post("/liveChat/messages", fake.insert)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 0).start()
    url = "http://127.0.0.1:%d" % runner.addresses[0][1]
    fake.now = 0.0
    fake.writer = ChatWriter("id", "secret", "refresh", token_url=f"{url}/token", api_url=url,
                             clock=lambda: fake.now)
    yield fake
    await fake.writer.close()
    await runner.cleanup()


async def test_the_second_message_costs_neither_a_token_nor_a_lookup(google):
    assert await google.writer.say(VIDEO, "one")
    assert await google.writer.say(VIDEO, "two")
    assert google.said == [("Bearer t1", "chat1", "one"), ("Bearer t1", "chat1", "two")]
    assert (google.tokens, google.lookups) == (1, 1)


async def test_a_token_is_renewed_before_it_expires(google):
    await google.writer.say(VIDEO, "one")
    google.now = 3599.0
    await google.writer.say(VIDEO, "two")
    assert google.said[-1][0] == "Bearer t2"


async def test_a_token_revoked_early_is_replaced_once(google):
    google.refuse = [(401, "authError")]
    assert await google.writer.say(VIDEO, "one")
    google.refuse = [(401, "authError"), (401, "authError")]
    assert not await google.writer.say(VIDEO, "two")


async def test_a_spent_quota_is_not_asked_again_until_later(google):
    google.refuse = [(403, "quotaExceeded")]
    assert not await google.writer.say(VIDEO, "one")
    assert not google.writer.ready
    assert not await google.writer.say(VIDEO, "two")
    google.now = REST_SECONDS + 1
    assert await google.writer.say(VIDEO, "three")


async def test_a_dead_refresh_token_says_what_to_do(google, caplog):
    google.token_error = "invalid_grant"
    assert not await google.writer.say(VIDEO, "one")
    assert not google.writer.ready
    assert "publish it" in caplog.text


async def test_a_refused_message_does_not_take_the_chat_away(google):
    google.refuse = [(400, "messageTextInvalid")]
    assert not await google.writer.say(VIDEO, "one")
    assert google.writer.ready
    assert await google.writer.say(VIDEO, "two")


async def test_a_stream_with_no_open_chat_is_not_written_to(google):
    google.live_chat = ""
    assert not await google.writer.say(VIDEO, "one")
    assert google.said == []
