"""PyAV H.264 decoding and YUV420 conversion."""

from __future__ import annotations

from typing import Any

from .protocol import EncodedPacket, StreamInfo


class DecoderError(RuntimeError):
    """Raised when the local PyAV runtime cannot decode the stream."""


class H264Decoder:
    """Decode scrcpy's Annex-B H.264 packets with a low-delay PyAV context."""

    def __init__(self, info: StreamInfo) -> None:
        try:
            import av  # type: ignore
        except ImportError as exc:
            raise DecoderError(
                "PyAV is missing. Run Install.cmd to provision the local runtime."
            ) from exc

        self.info = info
        self._av = av
        try:
            self._context = av.CodecContext.create("h264", "r")
            # The stream is already framed by scrcpy. One decoder thread avoids
            # adding a frame queue inside FFmpeg.
            self._context.thread_count = 1
            self._context.open()
        except Exception as exc:
            raise DecoderError(f"Could not open the PyAV H.264 decoder: {exc}") from exc
        self._codec_config = bytearray()
        self.frames_decoded = 0

    def decode(self, packet: EncodedPacket) -> list[Any]:
        if packet.is_config:
            self._codec_config.extend(packet.payload)
            return []

        payload = packet.payload
        if self._codec_config:
            payload = bytes(self._codec_config) + payload
            self._codec_config.clear()

        try:
            av_packet = self._av.Packet(payload)
            if packet.pts is not None:
                av_packet.pts = packet.pts
                av_packet.dts = packet.pts
            frames = self._context.decode(av_packet)
        except Exception as exc:
            raise DecoderError(f"PyAV could not decode the H.264 stream: {exc}") from exc
        self.frames_decoded += len(frames)
        return list(frames)

    def flush(self) -> list[Any]:
        try:
            frames = self._context.decode(None)
        except Exception as exc:
            raise DecoderError(f"PyAV decoder flush failed: {exc}") from exc
        self.frames_decoded += len(frames)
        return list(frames)


def frame_to_i420(frame: Any, *, width: int, height: int):
    """Return one contiguous I420 numpy array for pyvirtualcam."""

    try:
        import numpy as np  # type: ignore
    except ImportError as exc:
        raise DecoderError(
            "NumPy is missing. Run Install.cmd to provision the local runtime."
        ) from exc
    try:
        array = frame.to_ndarray(format="yuv420p")
    except Exception as exc:
        raise DecoderError(f"Could not convert a decoded frame to I420: {exc}") from exc
    expected = (height * 3 // 2, width)
    if tuple(array.shape) != expected:
        raise DecoderError(
            f"Decoded frame size does not match the stream header: {array.shape} != {expected}"
        )
    if array.dtype != np.uint8:
        array = array.astype(np.uint8, copy=False)
    return np.ascontiguousarray(array)

