"""Reading a YouTube live chat the way a browser does.

The shapes are the ones YouTube really sends, cut down to what is read. The
site is a small local server: what matters is what she hears of a chat that
drops, moves on, holds a line back for review or ends.
"""

import asyncio
import json

import pytest
from aiohttp import web

from src.core.skills.youtube import live, parse

NOW = 1_798_000_000_000_000
VIDEO, NEXT_VIDEO = "aaaaaaaaaaa", "bbbbbbbbbbb"


def line(text, name="@anna", *, id=None, usec=NOW, channel="UCanna", badges=(), **more):
    return {"addChatItemAction": {"item": {"liveChatTextMessageRenderer": {
        "id": id or f"{name}-{text}", "timestampUsec": str(usec),
        "message": {"runs": [{"text": text}]}, "authorName": {"simpleText": name},
        "authorExternalChannelId": channel,
        "authorBadges": [{"liveChatAuthorBadgeRenderer": b} for b in badges], **more}}}}


def event(renderer, **body):
    return {"addChatItemAction": {"item": {renderer: {
        "id": "e1", "timestampUsec": str(NOW), "authorName": {"simpleText": "@anna"},
        "authorExternalChannelId": "UCanna", **body}}}}


def only(action):
    (item, _), = parse.items([action])
    return item


# --- what the owner types ------------------------------------------------------


@pytest.mark.parametrize("typed, found", [
    ("@bea", ("channel", "@bea")),
    ("bea", ("channel", "@bea")),
    ("  @bea ", ("channel", "@bea")),
    ("UC" + "x" * 22, ("channel", "channel/UC" + "x" * 22)),
    ("https://www.youtube.com/@bea/streams", ("channel", "@bea")),
    ("youtube.com/channel/UC" + "x" * 22, ("channel", "channel/UC" + "x" * 22)),
    (f"https://www.youtube.com/watch?v={VIDEO}&t=3s", ("video", VIDEO)),
    (f"https://youtu.be/{VIDEO}?si=abc", ("video", VIDEO)),
    (f"https://youtube.com/live/{VIDEO}", ("video", VIDEO)),
    (f"https://studio.youtube.com/video/{VIDEO}/livestreaming", ("video", VIDEO)),
    ("", ("", "")),
    ("my channel", ("", "")),
    ("https://www.youtube.com/feed", ("", "")),
])
def test_a_channel_is_found_however_it_was_typed(typed, found):
    assert parse.locate(typed) == found


def watch_page(video, live=True, player=True):
    data = {"currentVideoEndpoint": {"watchEndpoint": {"videoId": video}},
            "contents": {"twoColumnWatchNextResults": {"results": {"results": {"contents": [
                {"videoPrimaryInfoRenderer": {"viewCount": {"videoViewCountRenderer": {
                    "viewCount": {"runs": [{"text": "12"}]}, **({"isLive": True} if live else {})}}}},
            ]}}}}}
    details = {"videoDetails": {"videoId": video, "isLive": live}} if player else {
        "playabilityStatus": {"status": "LOGIN_REQUIRED"}}
    return (f"<script>var ytInitialPlayerResponse = {json.dumps(details)};</script>"
            f"<script>var ytInitialData = {json.dumps(data)};</script>")


def test_a_live_stream_is_seen_even_when_youtube_withholds_the_player():
    assert parse.live_video(watch_page(VIDEO, player=False)) == VIDEO


def test_a_recording_of_an_old_stream_is_not_live():
    assert parse.live_video(watch_page(VIDEO, live=False)) is None


def test_a_channel_page_with_nothing_on_is_not_live():
    page = '<script>var ytInitialData = {"contents":{"twoColumnBrowseResultsRenderer":{}}};</script>'
    assert parse.live_video(page) is None
    assert parse.live_video("") is None


def test_a_stream_about_to_start_counts():
    page = f'<script>var ytInitialPlayerResponse = {{"videoDetails":{{"videoId":"{VIDEO}","isUpcoming":true}}}};</script>'
    assert parse.live_video(page) == VIDEO


# --- what a chat says ----------------------------------------------------------


def test_a_line_carries_who_wrote_it():
    item = only(line("hi bea", badges=[{"icon": {"iconType": "MODERATOR"}},
                                       {"customThumbnail": {"thumbnails": []}}]))
    assert (item.name, item.author_id, item.text) == ("anna", "UCanna", "hi bea")
    assert item.moderator and item.member and not item.broadcaster


def test_the_owner_of_the_channel_is_known():
    assert only(line("hi", badges=[{"icon": {"iconType": "OWNER"}}])).broadcaster


def test_emoji_are_read_as_what_they_are():
    message = {"runs": [
        {"text": "so good "}, {"emoji": {"emojiId": "🖤"}}, {"text": " "},
        {"emoji": {"emojiId": "UCx/abc", "isCustomEmoji": True, "shortcuts": [":_wave:", ":wave:"]}}]}
    assert only(line("", message=message)).text == "so good 🖤 :_wave:"


def test_a_super_chat_is_money_with_words():
    item = only(event("liveChatPaidMessageRenderer",
                      purchaseAmountText={"simpleText": "CA$50.00"},
                      message={"runs": [{"text": "play the song"}]}))
    assert item.render() == 'anna sent a super chat of CA$50.00 and said: "play the song"'
    assert item.units == 36.0


def test_a_sticker_is_money_without_words():
    item = only(event("liveChatPaidStickerRenderer", purchaseAmountText={"simpleText": "₩1,400"}))
    assert item.render() == "anna sent a super sticker of ₩1,400"
    assert 0.5 < item.units < 2


@pytest.mark.parametrize("paid, units", [
    ("€5.00", 5.0), ("$1,250.50", 1250.5), ("¥1,000", 6.5), ("", 0.0), ("PLN 20.00", 5.4)])
def test_what_was_given_is_counted_on_one_scale(paid, units):
    assert parse.worth(paid) == units


def test_a_gift_is_not_signed_and_still_has_a_name():
    item = only({"addChatItemAction": {"item": {"giftMessageViewModel": {
        "id": "g1", "text": {"content": "sent Treat"}, "authorName": {"content": "@anna "}}}}})
    assert item.render() == "anna sent Treat"
    assert item.author_id == ""


def test_a_new_member_is_told_from_an_old_one():
    new = only(event("liveChatMembershipItemRenderer",
                     headerSubtext={"runs": [{"text": "Welcome to "}, {"text": "the club"}]}))
    old = only(event("liveChatMembershipItemRenderer",
                     headerPrimaryText={"runs": [{"text": "Member for "}, {"text": "3"},
                                                 {"text": " months"}]},
                     message={"runs": [{"text": "still here"}]}))
    assert new.render() == "anna just became a member of the channel"
    assert old.render() == 'anna: Member for 3 months and said: "still here"'


def test_gifted_memberships_are_counted():
    item = only({"addChatItemAction": {"item": {
        "liveChatSponsorshipsGiftPurchaseAnnouncementRenderer": {
            "id": "s1", "timestampUsec": str(NOW), "authorExternalChannelId": "UCanna",
            "header": {"liveChatSponsorshipsHeaderRenderer": {
                "authorName": {"simpleText": "@anna"},
                "primaryText": {"runs": [{"text": "Sent "}, {"text": "50"}, {"text": " "},
                                         {"text": "the club"}, {"text": " gift memberships"}]}}}}}}})
    assert item.render() == "anna gifted 50 memberships"
    assert item.units == 250.0


def banner(*runs):
    return {"addBannerToLiveChatCommand": {"bannerRenderer": {"liveChatBannerRenderer": {
        "actionId": "b1", "contents": {"liveChatBannerRedirectRenderer": {
            "bannerMessage": {"runs": [{"text": r} for r in runs]}}}}}}}


def test_a_raid_is_told_from_the_banner_that_sends_viewers_away():
    raid = only(banner("@marco", " and their viewers just joined. Say hello!"))
    assert (raid.kind, raid.render()) == ("raid", "marco raided with their viewers")
    assert parse.items([banner("Don't miss out! People are going to watch something from ",
                               "@marco")]) == []


def test_a_pinned_line_is_not_news():
    pinned = {"addBannerToLiveChatCommand": {"bannerRenderer": {"liveChatBannerRenderer": {
        "actionId": "b1", "contents": line("the rules")["addChatItemAction"]["item"]}}}}
    assert parse.items([pinned]) == []


def test_what_a_moderator_took_down_was_never_said():
    actions = [line("rude", id="1"), line("spam", "@bot", id="2", channel="UCbot"),
               line("fine", id="3"),
               {"removeChatItemAction": {"targetItemId": "1"}},
               {"removeChatItemByAuthorAction": {"externalChannelId": "UCbot"}}]
    assert [i.text for i, _ in parse.items(actions)] == ["fine"]


def test_a_shape_nobody_has_seen_costs_one_line_and_not_the_chat():
    actions = [{"addChatItemAction": {"item": {"someNewRenderer": {"id": "x"}}}}, "nonsense",
               {"addChatItemAction": None}, {"brandNewAction": {"a": 1}}, line("still here")]
    assert [i.text for i, _ in parse.items(actions)] == ["still here"]


# --- following it --------------------------------------------------------------


class FakeYouTube:
    """A channel, what it is streaming, and a chat that hands out what it is given."""

    def __init__(self):
        self.on_air = {"@bea": VIDEO}
        self.backlog = []
        self.queue = []         # lists of actions, one per look
        self.ended = set()
        self.failures = 0
        self.no_chat = set()
        self.asked = []         # what each look at the chat asked to continue from
        self.visits = []

    async def channel(self, request):
        handle = request.match_info["handle"]
        self.visits.append(handle)
        if handle not in self.on_air:
            return web.Response(status=404)
        video = self.on_air[handle]
        return web.Response(text=watch_page(video) if video else "<html></html>",
                            content_type="text/html")

    async def page(self, request):
        video = request.query["v"]
        if video in self.no_chat or video in self.ended:
            return web.Response(text='<script>window["ytInitialData"] = {"contents":{}};</script>',
                                content_type="text/html")
        entry = [{"title": t, "continuation": {"reloadContinuationData": {
            "continuation": f"{video}|{t}"}}} for t in ("top", "all")]
        chat = {"continuations": [{"invalidationContinuationData": {
                    "continuation": f"{video}|top", "timeoutMs": 10000}}],
                "actions": self.backlog,
                "header": {"liveChatHeaderRenderer": {"viewSelector": {
                    "sortFilterSubMenuRenderer": {"subMenuItems": entry}}}}}
        data = json.dumps({"contents": {"liveChatRenderer": chat}})
        return web.Response(
            text=f'"INNERTUBE_CLIENT_VERSION":"2.2026"<script>window["ytInitialData"] = {data};</script>',
            content_type="text/html")

    async def look(self, request):
        body = await request.json()
        token = body["continuation"]
        self.asked.append(token)
        if self.failures:
            self.failures -= 1
            return web.Response(status=503)
        video = token.split("|")[0]
        if video in self.ended:
            return web.json_response({"responseContext": {}})
        # opening a chat again brings back everything that is still on the screen
        actions = list(self.backlog) if token.endswith("all") else []
        if self.queue and not token.endswith("all"):
            fresh = self.queue.pop(0)
            self.backlog += fresh
            actions += fresh
        return web.json_response({"continuationContents": {"liveChatContinuation": {
            "continuations": [{"invalidationContinuationData": {
                "continuation": f"{video}|next", "timeoutMs": 10000}}],
            "actions": actions}}})


@pytest.fixture
async def youtube(monkeypatch):
    for name in ("POLL_SECONDS", "OFFLINE_SECONDS", "RETRY_SECONDS"):
        monkeypatch.setattr(live, name, 0.01)
    site = FakeYouTube()
    app = web.Application()
    app.router.add_get("/live_chat", site.page)
    app.router.add_get("/{handle}/live", site.channel)
    app.router.add_post("/youtubei/v1/live_chat/get_live_chat", site.look)
    runner = web.AppRunner(app)
    await runner.setup()
    server = web.TCPSite(runner, "127.0.0.1", 0)
    await server.start()
    site.url = "http://127.0.0.1:%d" % runner.addresses[0][1]
    site.target = "@bea"
    site.heard = []

    async def hears(item):
        site.heard.append(item.text or item.kind)

    site.chat = live.LiveChat(lambda: site.target, hears, site=site.url)
    yield site
    await site.chat.stop()
    await runner.cleanup()


async def until(condition, seconds=5.0):
    async with asyncio.timeout(seconds):
        while not condition():
            await asyncio.sleep(0.005)


async def test_she_does_not_hear_what_was_said_before_she_came_in(youtube):
    youtube.backlog = [line("old", id="old", usec=NOW)]
    await youtube.chat.start()
    await until(lambda: youtube.chat.connected)
    youtube.queue.append([line("new", id="new", usec=NOW + 1)])
    await until(lambda: youtube.heard)
    assert youtube.heard == ["new"]


async def test_she_reads_all_of_it_and_not_the_top_chat(youtube):
    await youtube.chat.start()
    await until(lambda: youtube.asked)
    assert youtube.asked[0] == f"{VIDEO}|all"


async def test_a_dropped_connection_neither_repeats_nor_loses_a_line(youtube):
    await youtube.chat.start()
    await until(lambda: youtube.chat.connected)
    youtube.queue.append([line("one", id="1", usec=NOW + 1)])
    await until(lambda: youtube.heard == ["one"])

    youtube.failures = 2
    # written while she was away: it is on the screen when she is back
    youtube.backlog.append(line("two", id="2", usec=NOW + 2))
    await until(lambda: "two" in youtube.heard)
    youtube.queue.append([line("three", id="3", usec=NOW + 3)])
    await until(lambda: "three" in youtube.heard)
    assert youtube.heard == ["one", "two", "three"]


async def test_a_line_held_for_review_is_read_when_it_is_let_through(youtube):
    youtube.backlog = [line("old", id="old", usec=NOW + 5)]
    await youtube.chat.start()
    await until(lambda: youtube.chat.connected)
    held = line("was held", id="h", usec=NOW + 1)["addChatItemAction"]["item"]
    youtube.queue.append([{"replaceChatItemAction": {
        "targetItemId": "h", "replacementItem": held}}])
    await until(lambda: youtube.heard)
    assert youtube.heard == ["was held"]


async def test_the_next_stream_is_found_when_one_ends(youtube):
    await youtube.chat.start()
    await until(lambda: youtube.chat.video == VIDEO)
    youtube.ended.add(VIDEO)
    youtube.on_air["@bea"] = None
    await until(lambda: not youtube.chat.connected)
    youtube.on_air["@bea"] = NEXT_VIDEO
    await until(lambda: youtube.chat.video == NEXT_VIDEO)
    youtube.queue.append([line("back again", id="n", usec=NOW + 9)])
    await until(lambda: youtube.heard)
    assert youtube.heard == ["back again"]


async def test_a_channel_changed_in_the_dashboard_is_followed_at_once(youtube):
    youtube.on_air["@other"] = NEXT_VIDEO
    await youtube.chat.start()
    await until(lambda: youtube.chat.video == VIDEO)
    youtube.target = "@other"
    await until(lambda: youtube.chat.video == NEXT_VIDEO)


async def test_waiting_for_a_stream_ends_when_the_channel_changes(youtube, monkeypatch):
    monkeypatch.setattr(live, "OFFLINE_SECONDS", 600.0)
    youtube.on_air = {"@bea": None, "@other": NEXT_VIDEO}
    await youtube.chat.start()
    await until(lambda: youtube.visits)
    youtube.target = "@other"
    await until(lambda: youtube.chat.video == NEXT_VIDEO)


async def test_a_quiet_chat_is_left_when_the_channel_is_streaming_something_else(youtube, monkeypatch):
    monkeypatch.setattr(live, "QUIET_SECONDS", 0.05)
    await youtube.chat.start()
    await until(lambda: youtube.chat.video == VIDEO)
    youtube.on_air["@bea"] = NEXT_VIDEO
    await until(lambda: youtube.chat.video == NEXT_VIDEO)


@pytest.mark.parametrize("target, says", [
    ("@nobody", "there is no channel @nobody"), ("@bea", "has no chat to read")])
async def test_a_chat_that_is_not_there_is_said_once_and_looked_for_again(youtube, target, says):
    youtube.no_chat.add(VIDEO)
    youtube.target = target
    await youtube.chat.start()
    await until(lambda: len(youtube.visits) > 3)
    assert says in youtube.chat._said
    assert not youtube.chat.connected


async def test_a_handler_that_fails_does_not_stop_the_chat(youtube):
    heard = []

    async def clumsy(item):
        if item.text == "boom":
            raise RuntimeError("no")
        heard.append(item.text)

    youtube.chat._on_item = clumsy
    await youtube.chat.start()
    await until(lambda: youtube.chat.connected)
    youtube.queue.append([line("boom", id="1", usec=NOW + 1), line("ok", id="2", usec=NOW + 2)])
    await until(lambda: heard)
    assert heard == ["ok"]
