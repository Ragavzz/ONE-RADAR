"""All API routers, assembled for main.py to include."""

from . import auth, buyer_benchmark, chat, collections, files, fx, health, leave_notifications, market_radar, payslips, profiles, suppliers, tasks_notifications

ALL_ROUTERS = (
    health.router,
    auth.router,
    chat.router,
    files.router,
    payslips.router,
    profiles.router,
    market_radar.router,
    buyer_benchmark.router,
    suppliers.router,
    fx.router,
    tasks_notifications.router,
    leave_notifications.router,
    collections.router,
)
