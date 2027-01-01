import unittest

from news_admin.growth_events import EVENT_TYPES, validate_growth_event, growth_event_category


def sample(**changes):
    event = {
        "symbol": "ABC", "date": "2026-12-31", "event_type": "order",
        "title": "Order received", "description": "Company disclosure",
        "value": 100, "currency": "INR", "unit": "crore",
        "measure": "order_announced", "segment": None, "status": "announced",
        "source_name": "Company filing", "source_url": "https://example.com/filing.pdf",
        "source_date": "2026-12-31", "retrieved_on": "2027-01-01",
        "evidence_quote": "The company received an order.",
    }
    event.update(changes)
    return event


class GrowthEventValidationTests(unittest.TestCase):
    def test_six_types_map_to_display_labels(self):
        self.assertEqual(len(EVENT_TYPES), 6)
        self.assertEqual(growth_event_category("order_book"), "Order Book")
        self.assertEqual(growth_event_category("business"), "New Businesses")

    def test_valid_order_passes(self):
        self.assertEqual(validate_growth_event(sample()), [])

    def test_measure_cannot_be_used_for_wrong_type(self):
        errors = validate_growth_event(sample(event_type="capacity"))
        self.assertTrue(any("measure is not permitted" in e for e in errors))

    def test_order_book_requires_order_book_measure(self):
        errors = validate_growth_event(sample(event_type="order_book", measure="order_inflow"))
        self.assertTrue(any("measure is not permitted" in e for e in errors))

    def test_acquisition_has_no_measure(self):
        self.assertEqual(validate_growth_event(sample(
            event_type="acquisition", measure=None, status="announced",
            value=None, currency=None, unit=None
        )), [])

    def test_status_must_match_measure(self):
        errors = validate_growth_event(sample(measure="capex_actual", status="planned"))
        self.assertTrue(any("status is not permitted" in e for e in errors))

    def test_value_null_requires_null_currency_and_unit(self):
        errors = validate_growth_event(sample(value=None, currency="INR", unit="crore"))
        self.assertTrue(any("must be null when value is null" in e for e in errors))

    def test_source_requires_https(self):
        errors = validate_growth_event(sample(source_url="http://example.com"))
        self.assertTrue(any("HTTPS URL" in e for e in errors))

    def test_extra_fields_rejected(self):
        errors = validate_growth_event(sample(unreviewed_private_field="secret"))
        self.assertTrue(any("unexpected fields" in e for e in errors))

    def test_unknown_event_type_rejected(self):
        errors = validate_growth_event(sample(event_type="misc"))
        self.assertTrue(any("event_type is not one" in e for e in errors))

    def test_malformed_types_are_rejected_without_crashing(self):
        for changes in (
            {"event_type": []}, {"measure": []}, {"status": {}},
            {"source_url": "https://?"},
        ):
            with self.subTest(changes=changes):
                self.assertTrue(validate_growth_event(sample(**changes)))

    def test_source_url_rejects_credentials_and_invalid_port(self):
        for url in ("https://user:pass@example.com/a", "https://example.com:bad/a"):
            with self.subTest(url=url):
                errors = validate_growth_event(sample(source_url=url))
                self.assertTrue(any("valid HTTPS URL" in e for e in errors))


if __name__ == "__main__":
    unittest.main()
