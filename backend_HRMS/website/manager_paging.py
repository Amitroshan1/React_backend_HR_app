from flask import abort, request
from sqlalchemy import and_, or_


def scan_manager_rows(query, id_column):
    """Count with bounded queries that allow related lookups on MySQL."""
    query = query.order_by(None).order_by(id_column.desc())
    batch = query.limit(50).all()
    while batch:
        yield from batch
        if len(batch) < 50:
            break
        batch = query.filter(id_column < batch[-1].id).limit(50).all()


def manager_page(query, id_column, visible, legacy_order=None, *, sort_date=None, ascending=False, page_size=None, descending_group=None):
    """Read bounded batches while applying the existing manager visibility rules."""
    if descending_group is not None:
        group_column, group_value = descending_group
        legacy_order = (group_column.desc(), id_column.desc())
    if page_size is None and "limit" not in request.args:
        rows = query.order_by(None).order_by(*(legacy_order or (id_column.desc(),))).all()
        return [row for row in rows if visible(row)], {}

    limit = page_size or (5 if request.args.get("limit") == "5" else 4)
    before = request.args.get("before")
    order = [id_column.asc() if ascending else id_column.desc()]
    if descending_group is not None:
        order = legacy_order
    elif sort_date is not None:
        date_order = sort_date.asc() if ascending else sort_date.desc()
        order = [sort_date.is_(None).asc(), date_order, *order]

    def row_cursor(row):
        if descending_group is not None:
            return f"{group_value(row)}|{row.id}"
        if sort_date is None:
            return row.id
        value = getattr(row, sort_date.key)
        return f"{value.isoformat() if value else ''}|{row.id}"

    def after(cursor):
        try:
            if descending_group is not None:
                group, row_id = map(int, str(cursor).split("|"))
                return or_(group_column < group, and_(group_column == group, id_column < row_id))
            if sort_date is None:
                return id_column < int(cursor)
            raw_date, raw_id = str(cursor).split("|")
            row_id = int(raw_id)
            value = sort_date.type.python_type.fromisoformat(raw_date) if raw_date else None
        except ValueError:
            abort(400, "Invalid manager list cursor.")
        id_after = id_column > row_id if ascending else id_column < row_id
        if value is None:
            return and_(sort_date.is_(None), id_after)
        date_after = sort_date > value if ascending else sort_date < value
        return or_(date_after, sort_date.is_(None), and_(sort_date == value, id_after))

    rows = []
    query = query.order_by(None).order_by(*order)
    while len(rows) <= limit:
        batch = query if before is None else query.filter(after(before))
        candidates = batch.limit(limit + 1).all()
        for row in candidates:
            if visible(row):
                rows.append(row)
                if len(rows) > limit:
                    return rows[:limit], {"next_cursor": row_cursor(rows[limit - 1])}
        if len(candidates) <= limit:
            break
        before = row_cursor(candidates[-1])
    return rows, {"next_cursor": None}
