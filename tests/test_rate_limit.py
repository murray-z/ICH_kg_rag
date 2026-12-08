from ichkg.fetch.rate_limit import HostRateLimiter


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def test_first_request_does_not_wait():
    clock = FakeClock()
    limiter = HostRateLimiter(1.0, clock=clock, sleep=clock.sleep)
    assert limiter.wait("a.example") == 0.0


def test_second_request_waits_remaining_interval():
    clock = FakeClock()
    limiter = HostRateLimiter(1.0, clock=clock, sleep=clock.sleep)

    limiter.wait("a.example")
    clock.now += 0.3
    assert limiter.wait("a.example") == 0.7


def test_hosts_are_independent():
    clock = FakeClock()
    limiter = HostRateLimiter(1.0, clock=clock, sleep=clock.sleep)

    limiter.wait("a.example")
    assert limiter.wait("b.example") == 0.0
