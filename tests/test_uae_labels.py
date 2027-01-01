from backend.bulk import split_invoices
from muhaiminx.invoice_labels import read_labels

SAMPLE = """TAX INVOICE
Tax Invoice Number: INV-AE-1
Supplier Name: Demo LLC
TRN: 100000000000003
Subtotal: AED 1,200.00
VAT 5%: AED 60.00
Grand Total: AED 1,260.00
"""


def test_reads_uae_labels():
    assert read_labels(SAMPLE) == {
        "invoice_id": "INV-AE-1", "vendor_id": "TRN-100000000000003",
        "vendor_name": "Demo LLC", "amount": 1260.0, "currency": "AED",
    }


def test_labels_without_colon_and_trailing_currency():
    fields = read_labels("Invoice No INV-9\nTotal Amount 2,100.50 AED")
    assert (fields["invoice_id"], fields["amount"], fields["currency"]) == ("INV-9", 2100.5, "AED")


def test_invoice_date_is_not_an_invoice_number():
    assert "invoice_id" not in read_labels("Invoice Date: 31/12/2026")


def test_splits_on_invoice_number_label():
    text = "Invoice No: A-1\nTotal: 10\nInvoice No: A-2\nTotal: 20"
    assert len(split_invoices("x.txt", text.encode())) == 2
