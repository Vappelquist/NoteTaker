import numpy as np

SR = 16000


def tone(sec: float, amp: float = 0.3) -> np.ndarray:
    t = np.arange(int(sec * SR)) / SR
    return (amp * np.sin(2 * np.pi * 440 * t)).astype(np.float32)


def silence(sec: float) -> np.ndarray:
    return np.zeros(int(sec * SR), np.float32)


def speechlike(sec: float) -> np.ndarray:
    """Alternating 8 s of tone and 0.8 s pauses, like sentences with breaths."""
    n = int(round(sec * SR))
    period = tone(8.0).tolist() + silence(0.8).tolist()
    reps = n // len(period) + 1
    return np.array(period * reps, np.float32)[:n]
