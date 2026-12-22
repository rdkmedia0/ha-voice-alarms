"""Central European Time without a time zone database, which Windows Python lacks."""

from datetime import datetime, timedelta, tzinfo


class CentralEurope(tzinfo):
    """CET/CEST, summer time from the last Sunday of March to the last Sunday
    of October, changing at 01:00 UTC."""

    @staticmethod
    def _last_sunday(year, month):
        d = datetime(year, month + 1, 1) - timedelta(days=1)
        return d - timedelta(days=(d.weekday() + 1) % 7)

    def _summer(self, dt):
        start = self._last_sunday(dt.year, 3).replace(hour=2)
        end = self._last_sunday(dt.year, 10).replace(hour=3)
        return start <= dt.replace(tzinfo=None) < end

    def utcoffset(self, dt):
        return timedelta(hours=2 if self._summer(dt) else 1)

    def dst(self, dt):
        return timedelta(hours=1 if self._summer(dt) else 0)

    def tzname(self, dt):
        return "CEST" if self._summer(dt) else "CET"

    def fromutc(self, dt):
        naive = dt.replace(tzinfo=None)
        start = self._last_sunday(naive.year, 3).replace(hour=1)
        end = self._last_sunday(naive.year, 10).replace(hour=1)
        offset = timedelta(hours=2 if start <= naive < end else 1)
        return (naive + offset).replace(tzinfo=self)


TZ = CentralEurope()


def at(y, mo, d, h, mi, s=0, us=123000):
    return datetime(y, mo, d, h, mi, s, us, tzinfo=TZ)
