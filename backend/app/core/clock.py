from datetime import UTC, datetime, timedelta


class Clock:
    def __init__(self):
        self.offset = timedelta(0)

    def now(self) -> datetime:
        return datetime.now(UTC) + self.offset

    def advance(self, **delta):
        self.offset += timedelta(**delta)

    def stamp(self, **delta) -> str:
        moment = self.now() + timedelta(**delta)
        return moment.isoformat().replace("+00:00", "Z")


def parse_stamp(value: str) -> datetime:
    return datetime.fromisoformat(value)
