"""Shared input type and SQL predicates for dynamic product attributes."""
from typing import Annotated

from pydantic import Field, StringConstraints
from sqlalchemy import JSON, String, and_, case, cast, func, literal, select

from app.catalog.models import Product


AttributeKey = Annotated[str, StringConstraints(
    strip_whitespace=True, min_length=1, max_length=80, strict=True
)]
AttributeValue = Annotated[str, StringConstraints(
    strip_whitespace=True, min_length=1, max_length=200, strict=True
)]
AttributeFilters = Annotated[dict[AttributeKey, AttributeValue], Field(max_length=10)]


def attribute_matches(dialect: str, key: str, value: str):
    """Match one top-level scalar attribute, case-insensitively.

    Each requested attribute gets its own correlated EXISTS predicate;
    combining them with WHERE gives AND semantics.
    """
    if dialect == "sqlite":
        entry = func.json_each(Product.attributes).table_valued("key", "value", "type")
        scalar = and_(func.json_type(Product.attributes) == "object",
                      entry.c.type.in_(("text", "integer", "real")))
    elif dialect == "postgresql":
        # The existing column is JSON (not JSONB). json_each_text needs
        # an object; guard SQL NULL, JSON null and non-object values.
        obj = case(
            (func.json_typeof(Product.attributes) == "object", Product.attributes),
            else_=cast(literal("{}"), JSON),
        )
        entry = func.json_each_text(obj).table_valued("key", "value")
        scalar = func.json_typeof(Product.attributes.op("->")(entry.c.key)).in_(("string", "number"))
    else:
        raise ValueError(f"Unsupported attribute filtering database: {dialect}")

    return (
        select(1)
        .select_from(entry)
        .where(
            scalar,
            func.lower(func.trim(cast(entry.c.key, String))) == key.strip().lower(),
            func.lower(func.trim(cast(entry.c.value, String))) == value.strip().lower(),
        )
        .correlate(Product)
        .exists()
    )
