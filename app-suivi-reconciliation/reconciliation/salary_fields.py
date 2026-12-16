"""Montants signés EUR exacts, y compris au-delà des quinze chiffres SQLite."""
from decimal import Decimal, InvalidOperation
from django.core.exceptions import ValidationError
from django.db import models


class ExactEuroField(models.TextField):
    def to_python(self, value):
        try:
            amount = Decimal(str(value))
        except (InvalidOperation, ValueError, TypeError) as exc:
            raise ValidationError('Montant EUR invalide.') from exc
        if not amount.is_finite() or abs(amount) >= Decimal('1e16') or amount.as_tuple().exponent < -9:
            raise ValidationError('Montant EUR hors précision source.')
        return amount

    def from_db_value(self, value, expression, connection):
        return self.to_python(value)

    def get_prep_value(self, value):
        return str(self.to_python(value))
