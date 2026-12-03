"""Unit tests for the Category value object."""

import pytest

from expenses.domain import Category, ValidationError


# @trace -> D-6, REQ-3, UC-1, class:Category
def test_category_from_text_accepts_unseen_name():
    # Arrange: no category list, dropdown configuration or prior category record exists.

    # Act
    category = Category.from_text("Gifts")

    # Assert
    assert isinstance(category, Category)
    assert category.display_name() == "Gifts"


# @trace -> D-11, REQ-1, REQ-3, UC-1, class:Category, class:ValidationError
def test_category_from_text_rejects_blank():
    # Arrange
    blank_text = "   "

    # Act and Assert
    with pytest.raises(ValidationError) as exc_info:
        Category.from_text(blank_text)

    error = exc_info.value
    assert error.field == "category"
    assert error.message == "Category must not be empty."


# @trace -> D-6, REQ-3, UC-1, UC-3, class:Category
def test_category_from_text_trims_and_casefolds_for_matching():
    # Arrange
    food = Category.from_text("Food")
    lower_food = Category.from_text("food")
    padded_food = Category.from_text(" Food ")

    # Act
    food_key = food.key()
    lower_food_key = lower_food.key()
    padded_food_key = padded_food.key()

    # Assert
    assert food_key == "food"
    assert lower_food_key == "food"
    assert padded_food_key == "food"
    assert food.display_name() == "Food"
    assert lower_food.display_name() == "food"
    assert padded_food.display_name() == "Food"
