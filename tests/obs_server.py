"""A real obs-websocket v5 server on loopback, as much of it as the tests ask for."""

import base64
import io
import json
import threading
from contextlib import contextmanager

from PIL import Image
from websockets.exceptions import ConnectionClosed
from websockets.sync import server as wss

NOT_FOUND = 600


def jpeg(color="red", size=(1280, 720)) -> str:
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, "JPEG")
    return "data:image/jpg;base64," + base64.b64encode(out.getvalue()).decode()


class FakeOBS:
    """Scenes, what is on air, and everything it was asked."""

    def __init__(self):
        self.scenes = ["Game", "Just Chatting", "BRB"]
        self.current = "Game"
        self.screen = jpeg()
        self.asked = []
        self.silent = threading.Event()   # set: requests are read and never answered
        self.replay_buffer = True         # False: not running. None: not set up in OBS

    def answer(self, kind, data):
        """What one request gets back: its data, or an error code."""
        if kind == "GetCurrentProgramScene":
            return {"sceneName": self.current, "currentProgramSceneName": self.current}
        if kind == "GetSceneList":
            return {"currentProgramSceneName": self.current,
                    "scenes": [{"sceneName": s, "sceneIndex": i}
                               for i, s in enumerate(reversed(self.scenes))]}
        if kind == "GetSourceScreenshot":
            return {"imageData": self.screen} if data["sourceName"] in self.scenes else NOT_FOUND
        if kind == "SetCurrentProgramScene":
            if data["sceneName"] not in self.scenes:
                return NOT_FOUND
            self.current = data["sceneName"]
            return {}
        if kind == "GetReplayBufferStatus":
            return 604 if self.replay_buffer is None else {"outputActive": self.replay_buffer}
        if kind == "SaveReplayBuffer":
            return {} if self.replay_buffer else 501
        return {}

    def kinds(self):
        return [kind for kind, _ in self.asked]

    def handle(self, ws):
        try:
            ws.send(json.dumps({"op": 0, "d": {"obsWebSocketVersion": "5.5.0", "rpcVersion": 1}}))
            for raw in ws:
                message = json.loads(raw)
                if message["op"] == 1:
                    ws.send(json.dumps({"op": 2, "d": {"negotiatedRpcVersion": 1}}))
                elif message["op"] == 6:
                    self.reply(ws, message["d"])
        except ConnectionClosed:
            pass

    def reply(self, ws, request):
        kind, data = request["requestType"], request.get("requestData") or {}
        self.asked.append((kind, data))
        if self.silent.is_set():
            return
        found = self.answer(kind, data)
        failed = isinstance(found, int)
        status = {"result": not failed, "code": found if failed else 100}
        if failed:
            status["comment"] = "no"
        ws.send(json.dumps({"op": 7, "d": {
            "requestType": kind, "requestId": request["requestId"], "requestStatus": status,
            **({} if failed else {"responseData": found})}}))


@contextmanager
def running():
    """The server and its port, for as long as the block lasts."""
    obs = FakeOBS()
    server = wss.serve(obs.handle, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        obs.port = server.socket.getsockname()[1]
        yield obs
    finally:
        server.shutdown()
