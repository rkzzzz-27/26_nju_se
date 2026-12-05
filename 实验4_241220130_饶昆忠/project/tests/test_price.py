"""Price conversion boundaries for posting and filtering listings."""

import unittest
from decimal import localcontext

from campus_market.errors import MarketError
from campus_market.listings import bound_to_cents, price_to_cents


class PriceTests(unittest.TestCase):
    def assert_invalid(self, value, convert=price_to_cents):
        with self.assertRaises(MarketError) as caught:
            convert(value)
        self.assertEqual(caught.exception.code, "invalid_price")

    def test_minimum_listing_price(self):
        self.assertEqual(price_to_cents("0.01"), 1)

    def test_maximum_listing_price(self):
        self.assertEqual(price_to_cents("1000000.00"), 100_000_000)

    def test_integer_input(self):
        self.assertEqual(price_to_cents(5), 500)

    def test_float_input(self):
        self.assertEqual(price_to_cents(9.99), 999)

    def test_exact_under_low_precision_context(self):
        with localcontext() as context:
            context.prec = 2
            self.assertEqual(price_to_cents("12.34"), 1234)
            self.assertEqual(bound_to_cents("12.34"), 1234)

    def test_listing_zero_is_invalid(self):
        self.assert_invalid("0.00")

    def test_query_zero_is_valid(self):
        self.assertEqual(bound_to_cents("0.00"), 0)

    def test_negative_price(self):
        self.assert_invalid("-0.01")
        self.assert_invalid("-0.01", bound_to_cents)

    def test_above_maximum(self):
        self.assert_invalid("1000000.01")
        self.assert_invalid("1000000.01", bound_to_cents)

    def test_excess_fractional_digits(self):
        self.assert_invalid("1.001")
        self.assert_invalid("1.001", bound_to_cents)

    def test_boolean(self):
        self.assert_invalid(True)
        self.assert_invalid(True, bound_to_cents)

    def test_non_numeric_text(self):
        self.assert_invalid("面议")
        self.assert_invalid("面议", bound_to_cents)

    def test_non_finite_amount(self):
        for value in ("NaN", "Infinity"):
            with self.subTest(value=value):
                self.assert_invalid(value)
                self.assert_invalid(value, bound_to_cents)

    def test_large_decimal_exponent(self):
        self.assert_invalid("1e999998")
        self.assert_invalid("1e999998", bound_to_cents)
