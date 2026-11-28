from __future__ import annotations

import re

from triage.models import PaymentException

# Plain 8-17 digit runs, or digit groups separated by single spaces/dashes.
_ACCOUNT_RE = re.compile(r"\b(?:\d{8,17}|\d{3,4}(?:[ -]\d{3,4}){1,4})\b")


def _last4(value: str) -> str:
    return "****" + re.sub(r"\D", "", value)[-4:]


def _mask_match(m: re.Match[str]) -> str:
    digits = re.sub(r"\D", "", m.group(0))
    if not 8 <= len(digits) <= 17:
        return m.group(0)
    return _last4(digits)


class TokenMap:
    """Local raw-value -> token map. Never serialise or log this object."""

    def __init__(self) -> None:
        self._accounts: dict[str, str] = {}
        self._names: dict[str, str] = {}

    def account_token(self, raw: str) -> str:
        if raw not in self._accounts:
            n = len(self._accounts) + 1
            self._accounts[raw] = f"ACC_TOKEN_{n} ({_last4(raw)})"
        return self._accounts[raw]

    def name_token(self, raw: str) -> str:
        if raw not in self._names:
            self._names[raw] = f"NAME_TOKEN_{len(self._names) + 1}"
        return self._names[raw]

    def replacements(self) -> list[tuple[str, str]]:
        pairs = list(self._accounts.items()) + list(self._names.items())
        return sorted(pairs, key=lambda p: len(p[0]), reverse=True)

    def __repr__(self) -> str:
        return f"<TokenMap accounts={len(self._accounts)} names={len(self._names)} [values hidden]>"

    __str__ = __repr__

    def __reduce__(self):  # refuse pickling
        raise TypeError("TokenMap must not be serialised")


def mask_text(text: str, token_map: TokenMap | None = None) -> str:
    if token_map is not None:
        for raw, token in token_map.replacements():
            if raw:
                text = re.sub(re.escape(raw), lambda _m, t=token: t, text, flags=re.IGNORECASE)
    return _ACCOUNT_RE.sub(_mask_match, text)


def tokenise(exc: PaymentException) -> tuple[dict, TokenMap]:
    tmap = TokenMap()
    data = exc.model_dump(mode="json")
    data["debtor_account"] = tmap.account_token(exc.debtor_account)
    data["beneficiary_account"] = tmap.account_token(exc.beneficiary_account)
    data["beneficiary_name"] = tmap.name_token(exc.beneficiary_name)
    data["remarks"] = mask_text(exc.remarks, tmap)
    return data, tmap
