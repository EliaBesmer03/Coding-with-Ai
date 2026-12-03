'''Unit tests for the Money value object.'''

from decimal import Decimal

import pytest

from expenses.domain import Money, ValidationError


# @trace -> D-8, REQ-2, REQ-7, UC-3, class:Money
def test_money_add_formats_two_decimals():
    # Arrange
    first = Money.from_text('20.00')
    second = Money.from_text('30.00')

    # Act
    total = first.add(second)
    formatted = total.format()

    # Assert
    assert formatted == 'CHF 50.00'


# @trace -> D-6, REQ-2, UC-2, UC-3, class:Money
def test_money_format_uses_chf_and_two_decimals():
    # Arrange
    two_decimal_money = Money.from_text('12.50')
    shorter_money = Money.from_text('12.5')

    # Act
    two_decimal_formatted = two_decimal_money.format()
    shorter_formatted = shorter_money.format()

    # Assert
    assert two_decimal_formatted == 'CHF 12.50'
    assert shorter_formatted == 'CHF 12.50'


# @trace -> D-6, REQ-8, UC-1, class:Money
def test_money_from_text_accepts_smallest_positive_amount():
    # Arrange
    amount_text = '0.01'

    # Act
    money = Money.from_text(amount_text)
    value = money.to_decimal()
    formatted = money.format()

    # Assert
    assert value == Decimal('0.01')
    assert formatted == 'CHF 0.01'


# @trace -> D-6, REQ-2, UC-1, class:Money
def test_money_from_text_accepts_two_decimals_and_trailing_zeros():
    # Arrange
    one_decimal_text = '12.5'
    trailing_zero_text = '12.500'

    # Act
    one_decimal_money = Money.from_text(one_decimal_text)
    trailing_zero_money = Money.from_text(trailing_zero_text)
    one_decimal_value = one_decimal_money.to_decimal()
    trailing_zero_value = trailing_zero_money.to_decimal()
    one_decimal_formatted = one_decimal_money.format()
    trailing_zero_formatted = trailing_zero_money.format()

    # Assert
    assert one_decimal_value == Decimal('12.50')
    assert trailing_zero_value == Decimal('12.50')
    assert one_decimal_formatted == 'CHF 12.50'
    assert trailing_zero_formatted == 'CHF 12.50'


# @trace -> D-11, REQ-1, REQ-2, UC-1, class:Money, class:ValidationError
def test_money_from_text_rejects_more_than_two_decimals():
    # Arrange
    amount_text = '12.345'

    # Act
    with pytest.raises(ValidationError) as exc_info:
        Money.from_text(amount_text)

    # Assert
    assert exc_info.value.field == 'amount'


# @trace -> D-11, REQ-1, UC-1, class:Money, class:ValidationError
def test_money_from_text_rejects_non_numeric():
    # Arrange
    amount_text = 'abc'

    # Act
    with pytest.raises(ValidationError) as exc_info:
        Money.from_text(amount_text)

    # Assert
    assert exc_info.value.field == 'amount'


# @trace -> D-11, REQ-8, UC-1, class:Money, class:ValidationError
def test_money_from_text_rejects_zero_and_negative():
    # Arrange
    zero_text = '0'
    negative_text = '-5.00'

    # Act
    with pytest.raises(ValidationError) as zero_exc:
        Money.from_text(zero_text)
    with pytest.raises(ValidationError) as negative_exc:
        Money.from_text(negative_text)

    # Assert
    assert zero_exc.value.field == 'amount'
    assert negative_exc.value.field == 'amount'
