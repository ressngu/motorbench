"""Copper's resistance against temperature, as the analyses assume it.

The phase-resistance test refers its readings to 25 °C, the thermal
model heats the winding by its resistance at temperature, and the
shorted drag corrects for the winding's temperature, all with
copper's coefficient (decision 011): R(T) = R25 (1 + a (T - 25 °C)).
The simulator keeps its own copy of the coefficient (``sim.py``), so
its world stays independent of what the analyses assume.

AI usage: drafted with Claude; reviewed and edited by me.
"""

COPPER_COEFF_PER_K = 0.0039
"""Copper's temperature coefficient of resistance, a, from 25 °C.

0.00393 /K at 20 °C (NBS Handbook 100). Lee et al. (2019) note that
the heat rises with the winding's resistance as it warms.
"""

REFERENCE_C = 25.0
"""Temperature that resistances are referred to."""
