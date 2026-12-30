"""Written chats: where she answers, how much, and what she sees.

From a real evening on discord: two to five messages for every one received,
a discord joke answered in the game chat, a game event answered on the
dashboard, and photos she could only read as "[photo]".
"""

import base64

from src.core.perception.types import Author, Perception, PerceptionKind
from src.core.skills import pictures
from src.core.skills.base import SkillRegistry
from src.core.skills.plan.surface import PLAN_RULES
from tests.test_writing_back import Slow, mind

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def line(text="ciao", *, channel="99", message_id="m1", who="marco", pics=None):
    meta = {"channel_id": channel, "message_id": message_id,
            "conversation_key": f"telegram:{channel}"}
    if pics:
        meta["pictures"] = pics
    return Perception(kind=PerceptionKind.CHAT, surface="chat:telegram",
                      content=f"[{who}] {text}", meta=meta,
                      author=Author(platform="telegram", native_id=who, display_name=who))


# --- an answer, one more thought, then wait ---------------------------------------


async def test_a_third_message_with_nothing_new_is_held_once():
    m = mind(Slow(beat=0.0))
    m._batch = [line()]
    first = await m._send_text("telegram", "99", "ciao!")
    second = await m._send_text("telegram", "99", "come stai?")
    third = await m._send_text("telegram", "99", "comunque domani vado a caccia")
    again = await m._send_text("telegram", "99", "comunque domani vado a caccia")
    await m._drain_deliveries()

    assert first.startswith("Sending")
    assert second.startswith("Sending"), "a second thought is not a monologue"
    assert third.startswith("FAILED"), "two in a row are followed by waiting, not by more"
    assert again.startswith("Sending"), "asked again on purpose, it goes"


async def test_a_new_line_from_them_opens_the_chat_again():
    m = mind(Slow(beat=0.0))
    m._batch = [line()]
    await m._send_text("telegram", "99", "ciao!")
    m._batch.append(line("e tu?", message_id="m2"))
    assert (await m._send_text("telegram", "99", "tutto bene")).startswith("Sending")
    await m._drain_deliveries()


async def test_answering_two_people_in_one_chat_is_not_a_monologue():
    m = mind(Slow(beat=0.0))
    m._batch = [line(message_id="a", who="anna"), line(message_id="b", who="bruno")]
    assert (await m._send_text("telegram", "99", "ciao anna", reply_to="a")).startswith("Sending")
    assert (await m._send_text("telegram", "99", "ciao bruno", reply_to="b")).startswith("Sending")
    await m._drain_deliveries()


async def test_a_written_answer_does_not_push_her_to_keep_talking():
    m = mind(Slow(beat=0.0))
    m._batch = [line()]
    answer = await m._send_text("telegram", "99", "ciao!")
    await m._drain_deliveries()
    assert "do now what you said you would" not in answer
    assert "do not add to it" in answer


# --- the room it came from ---------------------------------------------------------


class Tool:
    def __init__(self, room=""):
        self.room = room


def test_a_discord_line_is_not_answered_in_the_game_chat_by_mistake():
    m = mind(Slow())
    m._batch = [line("lol")]
    held = m._wrong_room("mc_chat", Tool(room="minecraft:chat"))
    assert held and held.startswith("FAILED") and "telegram" in held
    assert m._wrong_room("mc_chat", Tool(room="minecraft:chat")) is None, "asked twice, it goes"


async def test_a_game_event_is_not_answered_on_the_dashboard_by_mistake():
    m = mind(Slow())
    m._batch = [Perception(kind=PerceptionKind.GAME, surface="game:mc", content="you died")]
    held = await m._write_page("sono morta")
    assert "did not write to you on the dashboard" in held
    assert m._sent == []
    assert "Sent" in await m._write_page("sono morta"), "asked twice, it goes"


async def test_the_dashboard_answers_the_dashboard():
    m = mind(Slow())
    m._batch = [Perception(kind=PerceptionKind.CHAT, surface="chat:ui", content="ciao",
                           author=Author(platform="ui", native_id="owner", display_name="ema",
                                         is_owner=True))]
    assert (await m._write_page("ciao!")).startswith("Sent")


def test_the_game_chat_answers_the_game():
    m = mind(Slow())
    m._batch = [line("lol"), Perception(kind=PerceptionKind.GAME, surface="game:mc",
                                        content="a creeper")]
    assert m._wrong_room("mc_chat", Tool(room="minecraft:chat")) is None


# --- the plan is hers and her owner's ------------------------------------------------


def test_the_plan_is_private():
    assert "private" in PLAN_RULES.lower()


def test_the_rendered_plan_says_it_is_private():
    from src.core.memory.store import MemoryStore
    plan = MemoryStore(":memory:").plan
    plan.add("attack players")
    assert "never tell anyone else" in plan.render()


# --- pictures --------------------------------------------------------------------------


def test_a_picture_is_read_off_its_bytes():
    assert pictures.data_url(PNG) == "data:image/png;base64," + base64.b64encode(PNG).decode()
    assert pictures.data_url(b"<html>") is None
    assert pictures.data_url(b"\xff\xd8\xff" + b"\x00" * (pictures.MAX_BYTES + 1)) is None


def test_only_discord_links_are_fetched():
    assert pictures.allowed("https://media.discordapp.net/attachments/1/2/a.png?width=10")
    assert pictures.allowed("https://cdn.discordapp.com/attachments/1/2/a.png")
    assert not pictures.allowed("http://cdn.discordapp.com/a.png")
    assert not pictures.allowed("https://127.0.0.1/a.png")
    assert not pictures.allowed("https://cdn.discordapp.com.evil.io/a.png")


async def test_a_link_somewhere_else_is_never_fetched():
    assert await pictures.fetch("http://169.254.169.254/latest") is None


def test_a_picture_sent_in_a_chat_reaches_the_model():
    skill = Slow()
    registry = SkillRegistry()
    registry.register(skill)
    url = pictures.data_url(PNG)
    sent = line("guarda", pics=pictures.attached(pictures.caption_for("marco", "telegram"), [url]))

    seen = registry.pictures([sent])
    assert [p.url for p in seen] == [url]
    assert "marco" in seen[0].caption
    assert registry.attachments([sent]) == seen


def test_a_model_that_cannot_see_stops_being_shown_pictures():
    skill = Slow()
    registry = SkillRegistry()
    registry.register(skill)
    sent = line("guarda", pics=[{"caption": "x", "url": pictures.data_url(PNG)}])
    registry.went_blind()
    assert registry.pictures([sent]) == []
    assert not skill.sees


def test_several_pictures_are_counted():
    shown = pictures.attached("[c]", ["a", None, "b"])
    assert [p["url"] for p in shown] == ["a", "b"]
    assert shown[1]["caption"].endswith("(2 of 2)")


# --- telegram photos ------------------------------------------------------------------


def test_a_telegram_photo_is_looked_at_in_a_size_that_fits():
    from types import SimpleNamespace as N

    from src.core.skills.telegram.surface import PHOTO_SIDE, _fitting
    sizes = [N(width=90, height=60, file_id="s"), N(width=1280, height=853, file_id="m"),
             N(width=2560, height=1706, file_id="l")]
    assert _fitting(sizes).file_id == "m"
    assert _fitting([N(width=PHOTO_SIDE * 3, height=10, file_id="x")]).file_id == "x"
    assert _fitting([]) is None


async def test_a_telegram_photo_becomes_a_picture():
    from types import SimpleNamespace as N

    from src.core.skills.telegram.surface import TelegramSkill

    class Handle:
        async def download_as_bytearray(self):
            return bytearray(PNG)

    class Bot:
        async def get_file(self, file_id):
            assert file_id == "m"
            return Handle()

    skill = TelegramSkill.__new__(TelegramSkill)
    skill.app = N(bot=Bot())
    message = N(photo=[N(width=800, height=600, file_id="m")])
    seen = await skill._looked_at(message, "photo", "marco")
    assert seen and seen[0]["url"].startswith("data:image/png;base64,")
    assert await skill._looked_at(N(), "sticker", "marco") == []
