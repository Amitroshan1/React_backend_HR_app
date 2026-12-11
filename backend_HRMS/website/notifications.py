from datetime import datetime, timedelta

from flask import Blueprint, current_app, jsonify, request
from flask_jwt_extended import jwt_required, get_jwt
from itsdangerous import BadSignature, URLSafeTimedSerializer
from sqlalchemy import and_, or_

from . import db
from .models.notification import Notification, NotificationState
from .datetime_utils import isoformat_api, utc_now
from .notification_service import live_notifications_enabled, notification_state_ready
from .tenant_context import current_admin, tenant_id_for_admin


notifications = Blueprint("notifications", __name__)


def _current_admin():
    return current_admin()


def _unread_inbox(query):
    query = query.filter(Notification.is_read.is_(False))
    if notification_state_ready():
        resolved = NotificationState.query.filter(
            NotificationState.notification_id == Notification.id, NotificationState.resolved_at.isnot(None),
        ).exists()
        query = query.filter(~resolved)
    return query


def _owned_notification_entities(rows, admin_id):
    """Identify employee-owned records whose notifications can use either a personal or a staff view."""
    from .models.attendance import AttendanceChangeRequest
    from .models.official_email_request import OfficialEmailRequest
    from .models.query import Query
    from .models.seperation import NocApplicationRequest

    owned = set()
    for kind, model, owner_column in (
        ("query", Query, Query.admin_id),
        ("attendance_change", AttendanceChangeRequest, AttendanceChangeRequest.admin_id),
        ("official_email_request", OfficialEmailRequest, OfficialEmailRequest.requested_by_admin_id),
        ("noc_application", NocApplicationRequest, NocApplicationRequest.admin_id),
    ):
        ids = {row.entity_id for row in rows if row.notif_type == kind and row.entity_id}
        if ids:
            entity_ids = db.session.query(model.id).filter(model.id.in_(ids), owner_column == admin_id)
            owned.update((kind, entity_id) for entity_id, in entity_ids)
    return owned


@notifications.route("/", methods=["GET"])
@notifications.route("", methods=["GET"])
@jwt_required()
def list_notifications():
    from .query import visible_query_notifications
    admin = _current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401

    limit = min(100, max(1, request.args.get("limit", type=int) or 20))
    notif_type = (request.args.get("type") or "").strip()

    q = visible_query_notifications(Notification.query.filter_by(recipient_admin_id=admin.id), admin)
    if "before" in request.args:
        before_id = request.args.get("before", type=int)
        if not before_id or before_id < 1:
            return jsonify(success=False, message="Invalid notification cursor"), 400
        cursor = q.filter(Notification.id == before_id).first()
        if not cursor:
            return jsonify(success=False, message="Notification list changed. Refresh and try again."), 400
        q = q.filter(or_(
            Notification.created_at < cursor.created_at,
            and_(Notification.created_at == cursor.created_at, Notification.id < cursor.id),
        ))
    if notif_type:
        q = q.filter(Notification.notif_type == notif_type)
    if request.args.get("unread") == "1":
        q = _unread_inbox(q)

    result = q.order_by(Notification.created_at.desc(), Notification.id.desc()).limit(limit + 1).all()
    rows = result[:limit]
    owned = _owned_notification_entities(rows, admin.id)
    resolved_at = {}
    if rows and notification_state_ready():
        resolved_at = dict(db.session.query(NotificationState.notification_id, NotificationState.resolved_at).filter(
            NotificationState.notification_id.in_([row.id for row in rows]),
            NotificationState.resolved_at.isnot(None),
        ))

    data = [
        {
            "id": n.id,
            "type": n.notif_type,
            "title": n.title,
            "body": n.body,
            "entity_type": n.entity_type,
            "entity_id": n.entity_id,
            "own_entity": (n.notif_type, n.entity_id) in owned,
            "is_read": bool(n.is_read),
            "resolved_at": isoformat_api(resolved_at.get(n.id)),
            "created_at": isoformat_api(n.created_at),
        }
        for n in rows
    ]

    next_cursor = rows[-1].id if len(result) > limit else None
    return jsonify(success=True, notifications=data, next_cursor=next_cursor), 200


@notifications.route("/unread-count", methods=["GET"])
@jwt_required()
def unread_count():
    admin = _current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401

    from .query import count_department_query_unread, visible_query_notifications

    claims = get_jwt() or {}
    emp_type = claims.get("emp_type") or getattr(admin, "emp_type", None)

    total = _unread_inbox(visible_query_notifications(Notification.query.filter_by(recipient_admin_id=admin.id), admin)).count()
    query_count = count_department_query_unread(admin.id, emp_type)
    kyb_count = _unread_inbox(Notification.query.filter_by(recipient_admin_id=admin.id, notif_type="tenant_kyb")).count()

    return jsonify(
        {
            "success": True,
            "unread_count": total,
            "query_unread_count": query_count,
            "query_new_count": query_count,
            "kyb_unread_count": kyb_count,
        }
    ), 200


@notifications.route("/live", methods=["POST"])
@jwt_required()
def live_notifications():
    admin = _current_admin()
    if not admin:
        return jsonify(success=False, message="Unauthorized user"), 401
    if not live_notifications_enabled():
        return jsonify(success=True, enabled=False, notifications=[])

    signer = URLSafeTimedSerializer(current_app.config["JWT_SECRET_KEY"], salt="hrms-notification-window-v1")
    audience = [admin.id, tenant_id_for_admin(admin)]
    now = utc_now()
    data = request.get_json(silent=True)
    token = data.get("window") if isinstance(data, dict) else None
    since = None
    if isinstance(token, str) and len(token) <= 2048:
        try:
            window = signer.loads(token, max_age=12 * 60 * 60)
            if window["audience"] == audience:
                since = datetime.fromisoformat(window["since"])
        except (BadSignature, KeyError, TypeError, ValueError):
            pass
    if since is None:
        window = signer.dumps({"audience": audience, "since": now.isoformat()})
        return jsonify(success=True, enabled=True, window=window, notifications=[])

    # Reconnects and unusually delayed polls leave older events in history.
    cutoff = max(since, now - timedelta(seconds=45))
    rows = (
        db.session.query(Notification.id, Notification.title)
        .join(NotificationState, NotificationState.notification_id == Notification.id)
        .filter(NotificationState.recipient_admin_id == admin.id,
                Notification.recipient_admin_id == admin.id, Notification.notif_type != "query",
                Notification.is_read.is_(False), NotificationState.published_at > cutoff,
                NotificationState.toasted_at.is_(None), NotificationState.resolved_at.is_(None))
        .order_by(Notification.id)
        .limit(50)
        .all()
    )
    claimed = []
    for notification_id, title in rows:
        still_unread = Notification.query.filter_by(id=notification_id, is_read=False).exists()
        updated = NotificationState.query.filter(
            NotificationState.notification_id == notification_id,
            NotificationState.toasted_at.is_(None), NotificationState.resolved_at.is_(None),
            still_unread,
        ).update({"toasted_at": now}, synchronize_session=False)
        if updated:
            claimed.append({"id": notification_id, "title": title})
    if rows:
        db.session.commit()
    return jsonify(success=True, enabled=True, window=token, notifications=claimed)


@notifications.route("/mark-read", methods=["POST"])
@jwt_required()
def mark_read():
    from .query import visible_query_notifications

    admin = _current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401

    data = request.get_json(silent=True) or {}
    ids = data.get("ids") or []
    notif_type = (data.get("type") or "").strip()
    mark_all = bool(data.get("all"))

    q = visible_query_notifications(Notification.query.filter_by(recipient_admin_id=admin.id, is_read=False), admin)
    if notif_type:
        q = q.filter(Notification.notif_type == notif_type)

    if mark_all:
        rows = q.all()
    elif isinstance(ids, list) and ids:
        rows = q.filter(Notification.id.in_(ids)).all()
    else:
        return jsonify({"success": False, "message": "Provide ids or all=true"}), 400

    for row in rows:
        row.is_read = True

    db.session.commit()
    return jsonify({"success": True, "updated": len(rows)}), 200
