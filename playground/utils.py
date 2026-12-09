def calculate_average(numbers):
    """Return the arithmetic mean of an iterable of numbers.

    Args:
        numbers: An iterable of numbers (list, tuple, generator, etc.),
            or None.

    Returns:
        The average as a float, or 0.0 if ``numbers`` is None or empty.
    """
    if numbers is None:
        return 0.0
    numbers = list(numbers)  # allow generators/iterators, which have no len()
    if not numbers:
        return 0.0
    return sum(numbers) / len(numbers)


def get_user_name(user):
    """Return the user's name in upper case.

    Args:
        user: A dict that may contain a "name" key.

    Returns:
        The upper-cased name as a string, or "" if ``user`` is not a
        non-empty dict or has no name.
    """
    if not user or not isinstance(user, dict):
        return ""
    name = user.get("name")
    if name is None:
        return ""
    return str(name).upper()
