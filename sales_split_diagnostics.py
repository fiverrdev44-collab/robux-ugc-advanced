"""Read-only diagnostics for sale webhook monetary fields.

No inferred gross revenue, payout calculation, database writes or new API calls.
The scan is limited to the existing Discord history window.
"""
import re
from collections import Counter

_MONEY = re.compile(r"\b(revenue|amount|price|robux|total|payout|proceeds|earnings|split|share)\b", re.I)
_SKIP = re.compile(r"\b(id|date|time|buyer|user|customer|transaction|asset|item)\b", re.I)
# Accept only plain integer Robux amounts; never echo arbitrary field contents.
_VALUE = re.compile(r"^\s*(?:R\$|Robux)?\s*([0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)\s*(?:Robux|R\$)?\s*$", re.I)


class AmountScan:
    def __init__(self):
        self.count = 0
        self.zero = 0
        self.fields = Counter()
        self.examples = []

    def observe(self, fields, recorded):
        self.count += 1
        self.zero += recorded == 0
        monetary = []
        for field in fields:
            label = str(getattr(field, "name", "") or "")
            # Report only simple monetary labels, not arbitrary embed text.
            label = re.sub(r"[^a-zA-Z ]", " ", label).strip().lower()
            label = " ".join(label.split())
            if not label or len(label) > 40 or not _MONEY.search(label) or _SKIP.search(label):
                continue
            self.fields[label] += 1
            value = _VALUE.fullmatch(str(getattr(field, "value", "") or ""))
            if value and len(value.group(1)) <= 18:
                monetary.append((label, int(value.group(1).replace(",", ""))))
        if len(self.examples) < 3:
            self.examples.append((recorded, monetary[:5]))

    def lines(self):
        out = [f"**Parsed zero amounts:** {self.zero}/{self.count}",
               "_Recorded amounts are not verified creator proceeds; zero may mean missing or retained-only revenue._"]
        if self.fields:
            out.append("**Monetary field labels:** " + ", ".join(
                f"{label} ({n})" for label, n in self.fields.most_common(6)))
        for recorded, amounts in self.examples:
            values = ", ".join(f"{label}=R${amount}" for label, amount in amounts)
            out.append(f"• Recorded R${recorded}; {values or 'no plain Robux amount fields'}")
        if self.count == 0:
            out.append("_No sale messages parsed; check the upstream notification provider._")
        return out
