from datetime import date, datetime
from zoneinfo import ZoneInfo

from finsight.core.config import get_settings


def today() -> date:
    """Business 'today' in the configured timezone (default Asia/Kuala_Lumpur), not the server's."""
    return datetime.now(ZoneInfo(get_settings().tz)).date()
