"""Coach budget report export (CSV via Pandas, PDF via ReportLab)."""
from __future__ import annotations

import io
from decimal import Decimal

import pandas as pd

from ...domain.entities import Trip, User
from ...domain.services import FXConverter, round_money


def trip_dataframes(trip: Trip, users: dict[str, User], fx: FXConverter,
                    currency: str) -> tuple[pd.DataFrame, pd.DataFrame, Decimal]:
    """Returns (expense lines, per-traveller summary, rate base->currency)."""
    currency = currency.upper()
    rate = fx.rate(trip.base_currency, currency)

    def name(uid: str) -> str:
        u = users.get(uid)
        return u.display_name if u else "Unknown"

    lines = [{
        "date": e.created_at.date().isoformat(),
        "description": e.description,
        "paid_by": name(e.payer_id),
        "type": "personal" if e.is_personal else e.split_type.value,
        "original_amount": e.amount,
        "original_currency": e.currency,
        f"amount_{currency}": round_money(e.amount_base * rate, currency),
    } for e in trip.expenses]
    df = pd.DataFrame(lines, columns=["date", "description", "paid_by", "type",
                                      "original_amount", "original_currency",
                                      f"amount_{currency}"])

    share: dict[str, Decimal] = {m: Decimal("0") for m in trip.member_ids}
    paid: dict[str, Decimal] = {m: Decimal("0") for m in trip.member_ids}
    for e in trip.expenses:
        paid[e.payer_id] = paid.get(e.payer_id, Decimal("0")) + e.amount_base
        for s in e.splits:
            share[s.user_id] = share.get(s.user_id, Decimal("0")) + s.amount_base
    bal = trip.balance()
    summary = pd.DataFrame([{
        "traveller": name(m),
        f"paid_{currency}": round_money(paid[m] * rate, currency),
        f"own_spend_{currency}": round_money(share[m] * rate, currency),
        f"net_balance_{currency}": round_money(bal.get(m, Decimal("0")) * rate, currency),
    } for m in trip.member_ids])
    return df, summary, rate


def to_csv(trip: Trip, users: dict[str, User], fx: FXConverter, currency: str) -> str:
    df, summary, rate = trip_dataframes(trip, users, fx, currency)
    currency = currency.upper()
    total = df[f"amount_{currency}"].sum() if len(df) else Decimal("0")
    buf = io.StringIO()
    buf.write(f"# WanderSync budget report: {trip.name}\n")
    buf.write(f"# Dates: {trip.start_date} to {trip.end_date}\n")
    buf.write(f"# Reporting currency: {currency} "
              f"(1 {trip.base_currency} = {rate:.6f} {currency})\n")
    df.to_csv(buf, index=False)
    buf.write(f"TOTAL,,,,,,{total}\n\n")
    summary.to_csv(buf, index=False)
    return buf.getvalue()


def to_pdf(trip: Trip, users: dict[str, User], fx: FXConverter, currency: str) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    df, summary, rate = trip_dataframes(trip, users, fx, currency)
    currency = currency.upper()
    total = df[f"amount_{currency}"].sum() if len(df) else Decimal("0")
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, title=f"{trip.name} budget report")
    st = getSampleStyleSheet()
    style = TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f3a5f")),
                        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                        ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
                        ("FONTSIZE", (0, 0), (-1, -1), 8)])

    def table(frame: pd.DataFrame) -> Table:
        data = [list(frame.columns)] + [[str(v) for v in row] for row in frame.values]
        t = Table(data, repeatRows=1)
        t.setStyle(style)
        return t

    story = [Paragraph(f"Budget report: {trip.name}", st["Title"]),
             Paragraph(f"{trip.start_date} to {trip.end_date} &middot; "
                       f"{len(trip.member_ids)} travellers &middot; reporting in {currency} "
                       f"(1 {trip.base_currency} = {rate:.6f} {currency})", st["Normal"]),
             Spacer(1, 12), Paragraph("Expenses", st["Heading2"]), table(df),
             Paragraph(f"<b>Total: {total} {currency}</b>", st["Normal"]),
             Spacer(1, 12), Paragraph("Per traveller", st["Heading2"]), table(summary)]
    doc.build(story)
    return buf.getvalue()
