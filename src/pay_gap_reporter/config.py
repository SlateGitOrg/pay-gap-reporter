"""Shared constants: component mapping, thresholds and the reference year."""

REFERENCE_YEAR = 2025

BASIC_COMPONENTS = ("base",)
COMPLEMENTARY_COMPONENTS = ("overtime", "shift_premium", "bonus", "allowance")
ALL_COMPONENTS = BASIC_COMPONENTS + COMPLEMENTARY_COMPONENTS

GENDERS = ("F", "M")

GAP_THRESHOLD = 0.05  # Article 10: 5% gap in a category
MIN_PER_GENDER = 10  # smallest group per gender for a decomposition
PROXY_CORRELATION = 0.5  # |r| between gender and a criterion that marks it as a possible proxy

DEFAULT_CRITERIA = ("tenure_years", "pay_scale_step", "night_shift_share", "location_zone")

PAY_BASIS = (
    "gross hourly pay = (basic + complementary) / paid hours; "
    "basic = base; complementary = overtime + shift_premium + bonus + allowance; "
    "paid hours = regular + overtime hours; gap = (male - female) / male"
)
