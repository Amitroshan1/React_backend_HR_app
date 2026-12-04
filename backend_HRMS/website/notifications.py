from flask import Blueprint, jsonify, request
from flask_jwt_extended import jwt_required, get_jwt

from . import db
from .models.Admin_models import Admin
from .models.notification import Notification
from .datetime_utils import isoformat_api
from .tenant_context import current_admin


notifications = Blueprint("notifications", __name__)


def _current_admin():
    return current_admin()


@notifications.route("/", methods=["GET"])
@notifications.route("", methods=["GET"])
@jwt_required()
def list_notifications():
    from .query import visible_query_notifications
    admin = _current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401

    limit = request.args.get("limit", type=int) or 20
    notif_type = (request.args.get("type") or "").strip()

    q = visible_query_notifications(Notification.query.filter_by(recipient_admin_id=admin.id), admin)
    if notif_type:
        q = q.filter(Notification.notif_type == notif_type)

    rows = q.order_by(Notification.created_at.desc(), Notification.id.desc()).limit(limit).all()

    data = [
        {
            "id": n.id,
            "type": n.notif_type,
            "title": n.title,
            "body": n.body,
            "entity_type": n.entity_type,
            "entity_id": n.entity_id,
            "is_read": bool(n.is_read),
            "created_at": isoformat_api(n.created_at),
        }
        for n in rows
    ]

    return jsonify({"success": True, "notifications": data}), 200


@notifications.route("/unread-count", methods=["GET"])
@jwt_required()
def unread_count():
    admin = _current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401

    from .query import count_department_query_unread, visible_query_notifications

    claims = get_jwt() or {}
    emp_type = claims.get("emp_type") or getattr(admin, "emp_type", None)

    total = visible_query_notifications(Notification.query.filter_by(recipient_admin_id=admin.id, is_read=False), admin).count()
    query_count = count_department_query_unread(admin.id, emp_type)
    kyb_count = Notification.query.filter_by(
        recipient_admin_id=admin.id, is_read=False, notif_type="tenant_kyb"
    ).count()

    return jsonify(
        {
            "success": True,
            "unread_count": total,
            "query_unread_count": query_count,
            "query_new_count": query_count,
            "kyb_unread_count": kyb_count,
        }
    ), 200


@notifications.route("/mark-read", methods=["POST"])
@jwt_required()
def mark_read():
    admin = _current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401

    data = request.get_json(silent=True) or {}
    ids = data.get("ids") or []
    notif_type = (data.get("type") or "").strip()
    mark_all = bool(data.get("all"))

    q = Notification.query.filter_by(recipient_admin_id=admin.id, is_read=False)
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
