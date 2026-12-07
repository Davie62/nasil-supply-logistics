"""Run against PostgreSQL before production to exercise real row-lock behavior."""
from concurrent.futures import ThreadPoolExecutor
from unittest import skipUnless

from django.db import close_old_connections, connection
from django.test import TransactionTestCase

from .models import InvoiceNumberSequence
from .services import next_invoice_number


@skipUnless(connection.vendor == "postgresql", "PostgreSQL row-lock integration test")
class ConcurrentInvoiceNumberTests(TransactionTestCase):
    def test_concurrent_allocations_are_unique(self):
        def allocate(_):
            close_old_connections()
            try:
                return next_invoice_number()
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=4) as pool:
            numbers = list(pool.map(allocate, range(8)))
        self.assertEqual(len(set(numbers)), 8)
        self.assertEqual(InvoiceNumberSequence.objects.get().last_number, 8)
