"""Customer invoice drafts: built only from an existing order, at most one live draft per order.

A draft is never issued, sent or taxed: without a configured tax profile it says so plainly
("tax not configured; no GST added"). Lines are frozen from the order's price snapshot.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from ..business_data.base import BusinessDataError, BusinessRepository
from ..business_data.models import Invoice, InvoiceLine, SalesOrder

INVOICEABLE = ("confirmed", "ready", "fulfilled")
NO_TAX = "Draft · tax not configured; no GST added. Not a tax invoice."


def resolve_order(repo: BusinessRepository, order_id: str | None, customer: str | None) -> SalesOrder:
    """The one order the invoice is for: by id, or the customer's only open (not cancelled) order."""
    if order_id:
        order = repo.get_sales_order(order_id.strip().upper())
        if order is None:
            raise BusinessDataError(f"Unknown order '{order_id}'")
        return order
    if not customer:
        raise BusinessDataError("Which order or customer is the invoice for?")
    known = repo.find_customer(customer)
    if known is None:
        raise BusinessDataError(f"No customer called '{customer}' in the records")
    orders = [o for o in repo.list_sales_orders(customer_id=known.id) if o.status in INVOICEABLE]
    if not orders:
        raise BusinessDataError(f"{known.name} has no order to invoice")
    if len(orders) > 1:
        uninvoiced = [o for o in orders if repo.live_invoice_for_order(o.id) is None]
        if len(uninvoiced) == 1:
            return uninvoiced[0]
        listed = ", ".join(f"{o.id} (due {o.fulfilment_date:%d %b})" for o in orders)
        raise BusinessDataError(f"{known.name} has {len(orders)} orders: {listed}. Which one?")
    return orders[0]


def tax_note(repo: BusinessRepository) -> str:
    profile = repo.get_setting("tax_profile", "not_configured")
    # Only an unconfigured profile is supported: a tax invoice needs rates and legal details we don't hold.
    return NO_TAX if profile == "not_configured" else f"Draft · tax profile '{profile}' not applied. Not a tax invoice."


def propose_invoice(repo: BusinessRepository, order: SalesOrder) -> dict[str, Any]:
    if order.status not in INVOICEABLE:
        raise BusinessDataError(f"{order.id} is {order.status}; only a live order can be invoiced")
    existing = repo.live_invoice_for_order(order.id)
    if existing:
        return {"existing_invoice_id": existing.id, "sales_order_id": order.id}
    lines = []
    for line in order.lines:
        if line.unit_price is None:
            raise BusinessDataError(f"{order.id} line {line.line_no} has no price; set the price before invoicing")
        product = repo.get_product(line.product_id)
        lines.append({"line_no": line.line_no, "product_id": line.product_id,
                      "description": product.name if product else line.product_id, "quantity": line.quantity,
                      "unit_price": str(line.unit_price), "amount": str(line.unit_price * line.quantity)})
    subtotal = sum((Decimal(l["amount"]) for l in lines), Decimal(0))
    return {"sales_order_id": order.id, "customer_id": order.customer_id, "customer_name": order.customer_name,
            "lines": lines, "subtotal": str(subtotal), "tax_note": tax_note(repo)}


def apply_invoice(repo: BusinessRepository, payload: dict[str, Any], action_id: str, today: date,
                  now: datetime) -> Invoice:
    """Create the confirmed draft once; a live draft for the order is returned instead of a second one."""
    existing = repo.live_invoice_for_order(payload["sales_order_id"])
    if existing:
        return existing
    return repo.create_invoice(Invoice(
        id=repo.next_invoice_id(), sales_order_id=payload["sales_order_id"], customer_id=payload["customer_id"],
        customer_name=payload["customer_name"], invoice_date=today, status="draft",
        subtotal=Decimal(payload["subtotal"]), tax_note=payload["tax_note"], source_action_id=action_id,
        lines=[InvoiceLine(**{**l, "unit_price": Decimal(l["unit_price"]), "amount": Decimal(l["amount"])})
               for l in payload["lines"]],
    ), now)


def rupees(value: Decimal) -> str:
    """8000 -> 'Rs. 8,000' (Rs. because the PDF's built-in fonts have no rupee sign)."""
    whole = value.quantize(Decimal(1)) if value == value.to_integral() else value.quantize(Decimal("0.01"))
    return f"Rs. {whole:,}"


def invoice_pdf(repo: BusinessRepository, invoice: Invoice) -> bytes:
    """A plain one-page draft invoice PDF."""
    from fpdf import FPDF  # imported here so the rest of the app never depends on it

    settings = repo.settings()
    pdf = FPDF(format="A4")
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 18)
    pdf.cell(0, 10, settings.get("business_name", "Business"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(0, 5, settings.get("city", ""), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)
    pdf.set_font("Helvetica", "B", 14)
    pdf.set_text_color(180, 40, 40)
    pdf.cell(0, 8, f"DRAFT INVOICE {invoice.id}", new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(0, 0, 0)
    pdf.set_font("Helvetica", "", 10)
    for label, value in (("Date", f"{invoice.invoice_date:%d %b %Y}"), ("Bill to", invoice.customer_name),
                         ("Order", invoice.sales_order_id), ("Status", "Draft (not issued, not sent)")):
        pdf.cell(28, 6, label)
        pdf.cell(0, 6, value, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)
    widths = (90, 20, 35, 35)
    pdf.set_font("Helvetica", "B", 10)
    for width, head in zip(widths, ("Item", "Qty", "Unit price", "Amount")):
        pdf.cell(width, 7, head, border="B", align="L" if head == "Item" else "R")
    pdf.ln()
    pdf.set_font("Helvetica", "", 10)
    for line in invoice.lines:
        for width, value, align in zip(widths, (line.description, str(line.quantity), rupees(line.unit_price),
                                                rupees(line.amount)), "LRRR"):
            pdf.cell(width, 7, value, align=align)
        pdf.ln()
    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(sum(widths[:3]), 8, "Subtotal", border="T", align="R")
    pdf.cell(widths[3], 8, rupees(invoice.subtotal), border="T", align="R")
    pdf.ln(12)
    pdf.set_font("Helvetica", "I", 9)
    pdf.multi_cell(0, 5, invoice.tax_note.replace("·", "-"))
    return bytes(pdf.output())
