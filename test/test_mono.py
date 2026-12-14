import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import mono  # noqa: E402

IBAN_A = "UA" + "1" * 27
IBAN_B = "UA" + "2" * 27


class MonoTests(unittest.TestCase):
    def test_amounts(self):
        self.assertEqual(mono.to_minor("1250.50"), 125050)
        self.assertEqual(mono.to_minor("1 250,5"), 125050)
        for bad in ("0", "-1", "abc", "1.005"):
            with self.assertRaises(ValueError):
                mono.to_minor(bad)

    def test_payment_is_built_and_checked(self):
        payload, idem = mono.build_payment(IBAN_A, IBAN_B, "12345678", "Receiver", "100", "Payment for services", ref="order-1")
        self.assertEqual(payload["amount"], 10000)
        self.assertEqual(payload["currency"], "980")
        again = mono.build_payment(IBAN_A, IBAN_B, "12345678", "Receiver", "100", "Payment for services", ref="order-1")[1]
        self.assertEqual(idem, again)  # same ref, same key: a retry never makes a second payment
        with self.assertRaises(ValueError):
            mono.build_payment("PL123", IBAN_B, "12345678", "R", "100", "Payment for services")
        with self.assertRaises(ValueError):
            mono.build_payment(IBAN_A, IBAN_B, "123", "R", "100", "Payment for services")
        with self.assertRaises(ValueError):
            mono.build_payment(IBAN_A, IBAN_B, "12345678", "R", "100", "short")

    def test_dates(self):
        self.assertIsInstance(mono.parse_when("2026-01-31"), int)
        with self.assertRaises(ValueError):
            mono.parse_when("yesterday-ish")


if __name__ == "__main__":
    unittest.main()
