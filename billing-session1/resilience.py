import asyncio
import time

from foundation import AdapterStop


class ControlledRead:
    def __init__(self, read, *, timeout=0.20, budget=0.55, attempts=2, backoff=0.03):
        self.read = read
        self.timeout, self.budget = timeout, budget
        self.max_attempts, self.backoff = attempts, backoff
        self.attempts = 0

    async def __call__(self, caller, args, request_id):
        deadline = time.monotonic() + self.budget
        for attempt in range(self.max_attempts):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            self.attempts += 1
            try:
                return await asyncio.wait_for(
                    self.read(caller, args, request_id),
                    timeout=min(self.timeout, remaining),
                )
            except TimeoutError:
                if attempt + 1 >= self.max_attempts:
                    break
                pause = self.backoff * (2 ** attempt)
                if time.monotonic() + pause >= deadline:
                    break
                await asyncio.sleep(pause)
        raise AdapterStop("invoice_timeout")

class FixedWindow:
    def __init__(self, limit=10, seconds=10.0, clock=time.monotonic):
        self.limit, self.seconds, self.clock = limit, seconds, clock
        self.windows = {}

    def take(self, key):
        now = self.clock()
        start, used = self.windows.get(key, (now, 0))
        if now - start >= self.seconds:
            start, used = now, 0
        if used >= self.limit:
            return False
        self.windows[key] = start, used + 1
        return True


class Breaker:
    def __init__(self, failures=2, cooldown=2.0, clock=time.monotonic):
        self.threshold, self.cooldown, self.clock = failures, cooldown, clock
        self.failures = 0
        self.open_until = 0.0

    def is_open(self):
        return self.clock() < self.open_until

    def success(self):
        self.failures = 0
        self.open_until = 0.0

    def failure(self):
        self.failures += 1
        if self.failures >= self.threshold:
            self.open_until = self.clock() + self.cooldown


class ProtectedRead:
    def __init__(self, read, *, limit=10):
        self.read = read
        self.limiter = FixedWindow(limit)
        self.breaker = Breaker()

    @property
    def attempts(self):
        return self.read.attempts

    async def __call__(self, caller, args, request_id):
        if self.breaker.is_open():
            raise AdapterStop("circuit_open")
        if not self.limiter.take((caller.tenant, caller.agent)):
            raise AdapterStop("rate_limited")
        try:
            result = await self.read(caller, args, request_id)
        except AdapterStop as exc:
            if str(exc) == "invoice_timeout":
                self.breaker.failure()
            raise
        self.breaker.success()
        return result