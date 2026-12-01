"""The dashboard can see her whatever draws her on stream."""

import pytest

from src.core.config import BrainConfig
from src.core.stage import StageChannel, public_config
from src.modules.avatar.body import companion_body
from src.modules.avatar.factory import build_avatar
from src.modules.avatar.mirror import MirroredAvatar
from src.modules.avatar.png import PngAvatar


class Obs:
    connections = 1

    def __init__(self):
        self.images = []

    def set_image(self, path):
        self.images.append(str(path))

    def set_media(self, path):
        self.images.append(str(path))


@pytest.fixture
def files(tmp_path):
    for name in ("idle.png", "talking.png", "bea.vrm"):
        (tmp_path / name).write_bytes(b"x")
    return tmp_path


def config(files=None, *, pictures=False, model=False, **stage) -> BrainConfig:
    cfg = BrainConfig()
    if pictures:
        cfg.avatar_map = {"neutral": {"idle": str(files / "idle.png"),
                                      "talking": str(files / "talking.png")}}
    if model:
        stage["model_path"] = str(files / "bea.vrm")
    cfg.stage = {**cfg.stage, **stage}
    return cfg


def published(channel):
    queue = channel.subscribe()
    out = []
    while not queue.empty():
        out.append(queue.get_nowait())
    return out


def watched():
    channel = StageChannel()
    sent = []
    channel.publish = lambda patch, _publish=channel.publish: (sent.append(patch), _publish(patch))
    return channel, sent


def test_a_setup_with_no_model_or_pictures_says_it_has_no_body():
    assert companion_body(config()) == "none"
    assert public_config(config())["companion_body"] == "none"
    assert companion_body(config(avatar_backend="model")) == "none"


def test_a_model_or_pictures_that_are_not_on_disk_are_no_body(tmp_path):
    cfg = config(model_path=str(tmp_path / "gone.vrm"))
    cfg.avatar_map = {"neutral": {"idle": str(tmp_path / "a.png"), "talking": str(tmp_path / "b.png")}}

    assert companion_body(cfg) == "none"


@pytest.mark.parametrize("stage, has, body", [
    ({}, {"pictures": True}, "png"),
    ({}, {"pictures": True, "model": True}, "model"),
    ({"png_render": "stage"}, {"pictures": True, "model": True}, "png"),
    ({"avatar_backend": "model"}, {"pictures": True, "model": True}, "model"),
    ({"avatar_backend": "vtube_studio"}, {"pictures": True}, "png"),
])
def test_the_companion_draws_what_the_stage_channel_will_be_told(files, stage, has, body):
    assert companion_body(config(files, **has, **stage)) == body


def test_the_companion_has_a_body_while_obs_draws_her_png(files):
    channel, sent = watched()
    avatar = build_avatar(config(files, pictures=True), Obs(), channel)

    avatar.show("neutral", "talking")
    avatar.mouth_at([[0.5, 0.5]], 30, "u1", 0)

    assert sent[0]["png"]["open"] == "neutral/talking"
    assert sent[1]["mouth_segment"]["id"] == "u1"


def test_the_companion_has_a_body_while_vtube_studio_draws_her(files):
    channel, sent = watched()
    avatar = build_avatar(config(files, model=True, avatar_backend="vtube_studio"), Obs(), channel)

    avatar.show("neutral", "idle")
    avatar.mouth([[0.5, 0.5]], 30)

    assert "expressions" in sent[0] and sent[1]["envelope_fps"] == 30


def test_mirroring_does_not_change_what_obs_is_told(files):
    cfg = config(files, pictures=True)
    alone, mirrored = Obs(), Obs()
    plain = PngAvatar(cfg, alone)
    wrapped = build_avatar(cfg, mirrored, StageChannel())
    for avatar in (plain, wrapped):
        avatar.show("neutral", "talking")
        avatar.mouth([[0.5, 0.5]], 30)
        avatar.show("neutral", "idle")
        avatar.close()

    assert isinstance(wrapped, MirroredAvatar)
    assert mirrored.images == alone.images


def test_a_body_added_from_the_dashboard_appears_without_touching_obs(files):
    obs, (channel, sent) = Obs(), watched()
    cfg = config()
    avatar = build_avatar(cfg, obs, channel)
    avatar.show("neutral", "idle")
    primary, before = avatar.primary, list(obs.images)

    cfg.stage["model_path"] = str(files / "bea.vrm")
    avatar.reload_config(cfg)

    assert avatar.primary is primary
    assert obs.images == before
    assert sent[-1]["mood"] == "neutral" and "expressions" in sent[-1]


def test_a_backend_already_on_the_stage_is_not_mirrored(files):
    for stage in ({"avatar_backend": "model"}, {"png_render": "stage"}):
        avatar = build_avatar(config(files, pictures=True, model=True, **stage), Obs(), StageChannel())
        assert not isinstance(avatar, MirroredAvatar)
