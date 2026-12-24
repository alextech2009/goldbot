"""NFR-MNT-03: a licensing hook point, designed but deliberately not
implemented — there is no license-key product today, but if one is ever
built, this is the one place that decision should be read from, not
scattered checks across views/commands.

is_licensed() always returning True keeps the app fully usable as-is;
wiring in real license-key validation later only means changing the body
of this one function, not hunting down every place a check belongs.
"""


def is_licensed() -> bool:
    return True
