"""Customer/vehicle identifier normalization shared across dealership features."""
import re

def indian_e164(value: str) -> str:
    number = value.strip().replace(' ', '').replace('-', '')
    if re.fullmatch(r'[6-9][0-9]{9}', number):
        number = '+91' + number
    elif re.fullmatch(r'91[6-9][0-9]{9}', number):
        number = '+' + number
    if not re.fullmatch(r'\+91[6-9][0-9]{9}', number):
        raise ValueError('Expected a valid Indian mobile number in +91 format')
    return number

def registration(raw: str) -> str | None:
    if not isinstance(raw, str):
        return None
    normalized = re.sub(r'[\s-]', '', raw).upper()
    return normalized if re.fullmatch(r'[A-Z]{2}[0-9]{1,2}[A-Z]{1,3}[0-9]{3,4}', normalized) else None
