from contracts import InvoiceArgs
from adapters import lookup_invoice

print(InvoiceArgs.model_validate({"invoice_id": "SAP-1234"})) # success
#print(InvoiceArgs.model_validate({"invoice_id": "SAP-12345"})) # error
#print(InvoiceArgs.model_validate({"invoice_id": "SAP-1234", "tenant": "acme"}))


# Lookup invoice
print(lookup_invoice("acme", "SAP-8841"))
print(lookup_invoice("acme", "SAP-1234"))