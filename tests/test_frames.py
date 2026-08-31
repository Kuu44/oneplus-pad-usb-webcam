import threading

from src.frames import LatestFrameQueue


def test_latest_frame_replaces_stale_pending_frame_without_blocking():
    queue = LatestFrameQueue[int]()
    assert queue.put(1)
    assert queue.put(2)
    assert queue.dropped == 1
    assert queue.get(timeout=0) == 2
    assert queue.get(timeout=0) is None


def test_queue_close_wakes_waiting_consumer_and_rejects_new_frames():
    queue = LatestFrameQueue[int]()
    result = []

    def consume():
        result.append(queue.get(timeout=2))

    thread = threading.Thread(target=consume)
    thread.start()
    queue.close()
    thread.join(timeout=1)
    assert result == [None]
    assert queue.put(3) is False

