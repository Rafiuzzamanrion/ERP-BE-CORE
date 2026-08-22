from app.modules.dashboard.services import dashboard_service
from app.modules.dashboard.services.dashboard_service import (
    get_low_stock_alerts,
    get_stats,
)

__all__ = ["dashboard_service", "get_stats", "get_low_stock_alerts"]
