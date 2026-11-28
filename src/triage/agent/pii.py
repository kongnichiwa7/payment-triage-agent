from __future__ import annotations

import re

from triage.models import PaymentException

# Fail safe: any sequence of >= 8 digits, groups joined by runs of whitespace (incl. thin
# space U+2009), dash, dot, slash, underscore or comma. Over-masks rather than leaks.
# No pattern-based exemptions; known non-PII values are protected by exact match instead.
_SEP = r"[\s.\-/_,\u2009]"
_ACCOUNT_RE = re.compile(rf"(?<!\d)\d+(?:{_SEP}+\d+)*(?!\d)")


def _last4(value: str) -> str:
    return "****" + re.sub(r"\D", "", value)[-4:]


def _mask_match(m: re.Match[str]) -> str:
    digits = re.sub(r"\D", "", m.group(0))
    if len(digits) < 8:
        return m.group(0)
    return _last4(digits)


def _mask_digits(text: str, protected: frozenset[str]) -> str:
    """Mask digit runs, leaving exact known non-PII values untouched."""
    if not protected:
        return _ACCOUNT_RE.sub(_mask_match, text)
    alt = "|".join(re.escape(p) for p in sorted(protected, key=len, reverse=True))
    # A protected value may not touch digits (even across a separator), so it cannot
    # split and hide part of a longer number.
    # Lookbehind must be fixed-width, so the "any run of separators" check on the
    # left side is done in code below.
    prot = re.compile(rf"(?<!\d)(?:{alt})(?!\d)(?!{_SEP}+\d)")
    sep_tail = re.compile(rf"{_SEP}*$")
    out, pos = [], 0
    for m in prot.finditer(text):
        before = text[: m.start()]
        if before[: sep_tail.search(before).start()][-1:].isdigit():
            continue  # touches an earlier digit run: mask it as part of that run
        out.append(_ACCOUNT_RE.sub(_mask_match, text[pos : m.start()]))
        out.append(m.group(0))
        pos = m.end()
    out.append(_ACCOUNT_RE.sub(_mask_match, text[pos:]))
    return "".join(out)


def _name_patterns(raw: str) -> list[re.Pattern[str]]:
    parts = [p for p in re.split(r"[\s,]+", raw.strip()) if p]
    if not parts:
        return []
    pats: list[str] = []
    for k in range(len(parts)):  # full name in any rotation, with optional comma
        rot = parts[k:] + parts[:k]
        pats.append(r",?\s+".join(re.escape(p) for p in rot))
    pats.sort(key=len, reverse=True)
    pats += [rf"(?<!\w){re.escape(p)}(?!\w)" for p in parts if len(p) >= 2]
    out = []
    for i, p in enumerate(pats):
        if i < len(parts):
            p = rf"(?<!\w){p}(?!\w)"
        out.append(re.compile(p, re.IGNORECASE))
    return out


class TokenMap:
    """Local raw-value -> token map. Never serialise or log this object."""

    def __init__(self) -> None:
        self._accounts: dict[str, str] = {}
        self._names: dict[str, str] = {}
        self._protected: set[str] = set()

    def protect(self, *values: str) -> None:
        """Register exact non-PII values (ids, amount, timestamp) exempt from digit masking."""
        self._protected.update(v for v in values if v)

    @property
    def protected(self) -> frozenset[str]:
        return frozenset(self._protected)

    def account_token(self, raw: str) -> str:
        if raw not in self._accounts:
            n = len(self._accounts) + 1
            self._accounts[raw] = f"ACC_TOKEN_{n} ({_last4(raw)})"
        return self._accounts[raw]

    def name_token(self, raw: str) -> str:
        if raw not in self._names:
            self._names[raw] = f"NAME_TOKEN_{len(self._names) + 1}"
        return self._names[raw]

    def apply(self, text: str) -> str:
        for raw, token in sorted(self._accounts.items(), key=lambda p: -len(p[0])):
            if raw:
                text = text.replace(raw, token)
        for raw, token in self._names.items():
            for pat in _name_patterns(raw):
                text = pat.sub(lambda _m, t=token: t, text)
        return text

    def __repr__(self) -> str:
        return f"<TokenMap accounts={len(self._accounts)} names={len(self._names)} [values hidden]>"

    __str__ = __repr__

    def __reduce__(self):  # refuse pickling
        raise TypeError("TokenMap must not be serialised")


def mask_text(text: str, token_map: TokenMap | None = None) -> str:
    if token_map is not None:
        text = token_map.apply(text)
    return _mask_digits(text, token_map.protected if token_map is not None else frozenset())


def tokenise(exc: PaymentException) -> tuple[dict, TokenMap]:
    tmap = TokenMap()
    data = exc.model_dump(mode="json")
    data["debtor_account"] = tmap.account_token(exc.debtor_account)
    data["beneficiary_account"] = tmap.account_token(exc.beneficiary_account)
    data["beneficiary_name"] = tmap.name_token(exc.beneficiary_name)
    # The record's own amount, plus the thousands-separated forms a writer commonly uses.
    amt = str(exc.amount)
    amt_comma = f"{exc.amount:,}"
    tmap.protect(exc.exception_id, exc.payment_ref, amt, amt_comma, amt_comma.replace(",", " "),
                 exc.timestamp.isoformat())
    data["remarks"] = mask_text(exc.remarks, tmap)
    return data, tmap
