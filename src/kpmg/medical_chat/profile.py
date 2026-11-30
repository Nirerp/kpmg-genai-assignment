"""Deterministic validation of the assignment's confirmed user profile."""

import re

from .kb import HMOS, TIERS


REQUIRED_TEXT = ("firstName", "lastName", "gender")


def valid_id(value: object) -> bool:
    if not isinstance(value, str) or re.fullmatch(r"[0-9]{9}", value) is None:
        return False
    digits = [int(digit) for digit in value]
    return sum((number if number < 10 else number - 9)
               for number in (digit * (1 if position % 2 == 0 else 2)
                              for position, digit in enumerate(digits))) % 10 == 0


def profile_issues(profile: dict) -> list[str]:
    issues = [key for key in REQUIRED_TEXT
              if not isinstance(profile.get(key), str) or not profile[key].strip()]
    if not valid_id(profile.get("idNumber")):
        issues.append("idNumber")
    age = profile.get("age")
    if isinstance(age, bool) or not isinstance(age, int) or not 0 <= age <= 120:
        issues.append("age")
    if profile.get("hmoName") not in HMOS:
        issues.append("hmoName")
    if not isinstance(profile.get("hmoCardNumber"), str) or not re.fullmatch(
        r"[0-9]{9}", profile["hmoCardNumber"]
    ):
        issues.append("hmoCardNumber")
    if profile.get("insuranceTier") not in TIERS:
        issues.append("insuranceTier")
    return issues
