from datetime import datetime, timedelta, timezone


BEIJING = timezone(timedelta(hours=8))


def beijing_time(value):
    stamp = datetime.fromisoformat(value) if isinstance(value, str) else value
    # Older archives contain local timestamps without an explicit offset.
    if stamp.tzinfo is None:
        return stamp.replace(tzinfo=BEIJING)
    return stamp.astimezone(BEIJING)


def display_time(value, empty='-', *, minutes=False):
    if not value:
        return empty
    try:
        stamp = beijing_time(value)
    except ValueError:
        return value
    return stamp.strftime('%Y-%m-%d %H:%M' if minutes else '%Y-%m-%d %H:%M:%S')
