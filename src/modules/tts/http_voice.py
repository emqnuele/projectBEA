"""What every voice that lives behind an http request has in common.

A kept connection, opened again when it had gone; samples handed over while
the rest is still on the wire; and a download that stops when nobody is going
to hear it. What an engine adds is its request and how to read the answer.
"""

import asyncio
import contextlib
import threading
from typing import Any, Dict, Iterator, Optional, Tuple

import numpy as np
import requests

from src.interfaces.base_interfaces import TTSInterface
from src.utils.connections import stale
from src.utils.logger import get_logger
from src.utils.warm import Warmer

logger = get_logger("bea.tts.http")

CONNECT_TIMEOUT_S = 10.0
READ_TIMEOUT_S = 60.0
TIMEOUT = (CONNECT_TIMEOUT_S, READ_TIMEOUT_S)

_abandoned: set = set()


class HttpVoice(TTSInterface):
    # most of a request is waiting, so the next piece can be asked for meanwhile
    pieces_in_flight = 2

    def __init__(self) -> None:
        self.client = requests.Session()
        self.warm = Warmer(self._open_connection)
        # why the last piece came out silent, for the page that asks; "" when it did not
        self.last_error = ""

    @property
    def ready(self) -> bool:
        """Whether there is anybody to ask."""
        return True

    def _open_connection(self) -> None:
        raise NotImplementedError

    def _stream_sync(self, text: str, prosody=None, stop: Optional[threading.Event] = None,
                     opened: Optional[list] = None) -> Iterator[Tuple[np.ndarray, int]]:
        """The answer in blocks. Appends the response to `opened`, and ends when `stop` is set."""
        raise NotImplementedError

    def _whole_sync(self, text: str, prosody=None) -> Tuple[np.ndarray, int]:
        blocks = list(self._stream_sync(text, prosody))
        if not blocks:
            return np.zeros(0, dtype=np.float32), 24000
        return louder(np.concatenate([audio for audio, _ in blocks]), prosody), blocks[0][1]

    def send(self, url: str, headers: Dict[str, str], payload: Any, stream: bool = False):
        """One request, sent again once if the kept connection had gone."""
        try:
            return self.client.post(url, headers=headers, json=payload,
                                    stream=stream, timeout=TIMEOUT)
        except requests.ConnectionError as e:
            if not stale(e):
                raise
            logger.debug(f"the kept connection had gone ({e}); sending again")
            return self.client.post(url, headers=headers, json=payload,
                                    stream=stream, timeout=TIMEOUT)

    async def generate_stream(self, text: str, prosody=None):
        if not text:
            return

        loop = asyncio.get_running_loop()
        queue: asyncio.Queue = asyncio.Queue()
        stop = threading.Event()
        opened: list = []

        def pump():
            try:
                for block in self._stream_sync(text, prosody, stop, opened):
                    loop.call_soon_threadsafe(queue.put_nowait, block)
            except Exception as e:
                if not stop.is_set():
                    self.last_error = str(e)
                    logger.error(f"stream failed: {e}")
            finally:
                with contextlib.suppress(RuntimeError):
                    loop.call_soon_threadsafe(queue.put_nowait, None)

        worker = asyncio.create_task(asyncio.to_thread(pump))
        try:
            while True:
                block = await queue.get()
                if block is None:
                    break
                yield louder(block[0], prosody), block[1]
        finally:
            if worker.done():
                await worker
            else:
                # a barge-in must not wait for audio nobody will hear
                stop.set()
                for resp in opened:
                    with contextlib.suppress(Exception):
                        resp.close()
                _abandoned.add(worker)
                worker.add_done_callback(_abandoned.discard)

    async def generate_audio(self, text: str, prosody=None) -> Tuple[np.ndarray, int]:
        if not text or not self.ready:
            return np.zeros(0, dtype=np.float32), 24000
        try:
            made = await asyncio.to_thread(self._whole_sync, text, prosody)
            self.last_error = ""
            return made
        except Exception as e:
            self.last_error = str(e)
            logger.error(f"synthesis failed: {e}")
            return np.zeros(0, dtype=np.float32), 24000


def louder(samples: np.ndarray, prosody) -> np.ndarray:
    """The mood's volume, applied here for an engine with no field for it."""
    if prosody is None or prosody.volume == 1.0:
        return samples
    return np.clip(samples * prosody.volume, -1.0, 1.0).astype(np.float32)
