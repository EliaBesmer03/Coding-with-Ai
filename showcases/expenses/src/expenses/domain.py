'''Domain model for the expense tracker.'''

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation


# @trace -> class:ValidationError, UC-1, REQ-1, REQ-2, REQ-3, REQ-8
class ValidationError(Exception):
    field: str
    message: str

    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field
        self.message = message


# @trace -> class:Money, UC-1, UC-2, UC-3, REQ-1, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-8, REQ-9
class Money:
    __amount: Decimal

    def __init__(self, amount: Decimal) -> None:
        self.__amount = amount

    # @trace -> class:Money, UC-1, REQ-1, REQ-2, REQ-3, REQ-6, REQ-8, REQ-9
    @classmethod
    def from_text(cls, text: str) -> Money:
        raw = text.strip()
        message = 'Amount must be a positive number with at most two decimals.'
        if not raw:
            raise ValidationError('amount', message)
        try:
            value = Decimal(raw)
        except (InvalidOperation, ValueError):
            raise ValidationError('amount', message) from None
        if not value.is_finite():
            raise ValidationError('amount', message)
        if value <= Decimal('0'):
            raise ValidationError('amount', message)
        exponent = value.normalize().as_tuple().exponent
        if not isinstance(exponent, int) or exponent < -2:
            raise ValidationError('amount', message)
        return cls(value)

    # @trace -> class:Money, UC-3, REQ-2, REQ-3, REQ-5, REQ-7, REQ-9
    def add(self, other: Money) -> Money:
        return Money(self.__amount + other.__amount)

    # @trace -> class:Money, UC-2, UC-3, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-9
    def format(self) -> str:
        formatted = self.__amount.quantize(Decimal('0.01'))
        return 'CHF ' + format(formatted, 'f')

    # @trace -> class:Money, UC-1, UC-2, UC-3, REQ-2, REQ-5, REQ-6, REQ-7
    def to_decimal(self) -> Decimal:
        return self.__amount


# @trace -> class:Category, UC-1, UC-2, UC-3, REQ-1, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-8, REQ-9
class Category:
    __name: str
    __key: str

    def __init__(self, name: str, key: str) -> None:
        self.__name = name
        self.__key = key

    # @trace -> class:Category, UC-1, REQ-1, REQ-2, REQ-3, REQ-6, REQ-8, REQ-9
    @classmethod
    def from_text(cls, text: str) -> Category:
        name = text.strip()
        if not name:
            raise ValidationError('category', 'Category must not be empty.')
        return cls(name, name.casefold())

    # @trace -> class:Category, UC-2, UC-3, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-9
    def display_name(self) -> str:
        return self.__name

    # @trace -> class:Category, UC-3, REQ-3, REQ-5
    def key(self) -> str:
        return self.__key


# @trace -> class:Expense, UC-1, UC-2, REQ-1, REQ-2, REQ-3, REQ-6, REQ-8, REQ-9, CON-3
@dataclass(frozen=True)
class Expense:
    id: int
    amount: Money
    category: Category
    date: date
    note: str
    recurring: bool

    # @trace -> class:Expense, UC-1, REQ-1, REQ-2, REQ-3, REQ-6, REQ-8, REQ-9, CON-3
    @classmethod
    def create(
        cls,
        amount: Money,
        category: Category,
        date: date,
        note: str,
        recurring: bool = False,
    ) -> Expense:
        return cls(
            id=0,
            amount=amount,
            category=category,
            date=date,
            note=note,
            recurring=recurring,
        )


# @trace -> class:CategoryTotal, UC-3, REQ-2, REQ-3, REQ-5, REQ-7, REQ-9
@dataclass(frozen=True)
class CategoryTotal:
    category: Category
    total: Money

    # @trace -> class:CategoryTotal, UC-3, REQ-2, REQ-3, REQ-5, REQ-7, REQ-9
    @classmethod
    def create(cls, category: Category, total: Money) -> CategoryTotal:
        return cls(category=category, total=total)


# @trace -> class:MonthlyTotals, UC-3, REQ-2, REQ-3, REQ-5, REQ-7, REQ-9
@dataclass(frozen=True)
class MonthlyTotals:
    year: int
    month: int
    lines: list[CategoryTotal]
    grand_total: Money

    # @trace -> class:MonthlyTotals, UC-3, REQ-2, REQ-3, REQ-5, REQ-7, REQ-9
    @classmethod
    def create(cls, year: int, month: int, lines: list[CategoryTotal], grand_total: Money) -> MonthlyTotals:
        return cls(year=year, month=month, lines=lines, grand_total=grand_total)
