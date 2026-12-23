"""This module contains the tracked object classes.

TrackedObject forms the basis for both the TrackedDict and the TrackedList.

A function for automatic conversion of dicts and lists to their tracked
counterparts is also included.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Iterator, Mapping
from itertools import chain
from typing import Any, ClassVar, TypeVar

from sqlalchemy.ext.mutable import Mutable

logger = logging.getLogger(__name__)

_T = TypeVar("_T")


class TrackedObject:
    """A base class for delegated change-tracking."""

    _type_mapping: ClassVar[dict[type, type[TrackedObject]]] = {}
    parent: TrackedObject | None

    def __new__(cls, *args: Any, **kwds: Any) -> TrackedObject:
        tracked = super().__new__(cls, *args, **kwds)
        tracked.parent = None
        return tracked

    def changed(self, message: str | None = None, *args: Any) -> None:
        """Marks the object as changed.

        If a `parent` attribute is set, the `changed()` method on the parent
        will be called, propagating the change notification up the chain.

        The message (if provided) will be debug logged.
        """
        if message is not None:
            logger.debug("%s: %s", self._repr(), message % args)
        logger.debug("%s: changed", self._repr())
        if self.parent is not None:
            self.parent.changed()
        elif isinstance(self, Mutable):
            super().changed()  # type: ignore[misc]

    @classmethod
    def register(cls, origin_type: type) -> Any:
        """Decorator for mutation tracker registration.

        The provided `origin_type` is mapped to the decorated class such that
        future calls to `convert()` will convert the object of `origin_type`
        to an instance of the decorated class.
        """

        def decorator(tracked_type: _T) -> _T:
            """Adds the decorated class to the `_type_mapping` dictionary."""
            cls._type_mapping[origin_type] = tracked_type  # type: ignore[assignment]
            return tracked_type

        return decorator

    @classmethod
    def convert(cls, obj: Any, parent: TrackedObject | None) -> Any:
        """Converts objects to registered tracked types

        This checks the type of the given object against the registered tracked
        types. When a match is found, the given object will be converted to the
        tracked type, its parent set to the provided parent, and returned.

        If its type does not occur in the registered types mapping, the object
        is returned unchanged.
        """
        replacement_type = cls._type_mapping.get(type(obj))
        if replacement_type is not None:
            new = replacement_type(obj)
            new.parent = parent
            return new
        return obj

    def convert_iterable(self, iterable: Iterable[Any]) -> Iterator[Any]:
        """Generator to `convert` every member of the given iterable."""
        return (self.convert(item, self) for item in iterable)

    def convert_items(self, items: Iterable[tuple[Any, Any]]) -> Iterator[tuple[Any, Any]]:
        """Generator like `convert_iterable`, but for 2-tuple iterators."""
        return ((key, self.convert(value, self)) for key, value in items)

    def convert_mapping(
        self, mapping: Mapping[Any, Any] | Iterable[tuple[Any, Any]]
    ) -> Iterator[tuple[Any, Any]]:
        """Convenience method to track either a dict or a 2-tuple iterator."""
        if isinstance(mapping, dict):
            return self.convert_items(iter(mapping.items()))
        return self.convert_items(mapping)

    def _repr(self) -> str:
        """Simple object representation."""
        return "<%(namespace)s.%(type)s object at 0x%(address)0xd>" % {
            "namespace": __name__,
            "type": type(self).__name__,
            "address": id(self),
        }


@TrackedObject.register(dict)
class TrackedDict(TrackedObject, dict[Any, Any]):
    """A TrackedObject implementation of the basic dictionary."""

    def __init__(self, source: Any = (), **kwds: Any) -> None:
        super().__init__(chain(self.convert_mapping(source), self.convert_mapping(kwds)))

    def __ior__(self, other: Any) -> TrackedDict:  # type: ignore[misc]
        self.changed("__ior__: %r", other)
        return super().__ior__(self.convert(other, self))

    def __setitem__(self, key: Any, value: Any) -> None:
        self.changed("__setitem__: %r=%r", key, value)
        super().__setitem__(key, self.convert(value, self))

    def __delitem__(self, key: Any) -> None:
        self.changed("__delitem__: %r", key)
        super().__delitem__(key)

    def clear(self) -> None:
        self.changed("clear")
        super().clear()

    def pop(self, *key_and_default: Any) -> Any:
        self.changed("pop: %r", key_and_default)
        return super().pop(*key_and_default)

    def popitem(self) -> tuple[Any, Any]:
        self.changed("popitem")
        return super().popitem()

    def update(self, source: Any = (), **kwds: Any) -> None:  # type: ignore[override]
        self.changed("update(%r, %r)", source, kwds)
        super().update(chain(self.convert_mapping(source), self.convert_mapping(kwds)))

    def setdefault(self, key: Any, default: Any = None) -> Any:
        if key in self:
            return self[key]

        # this calls __setitem__, which converts the value and calls changed()
        self[key] = default
        # the value at self[key] may be a new TrackedObject, so return
        # self[key] instead of default
        return self[key]


@TrackedObject.register(list)
class TrackedList(TrackedObject, list[Any]):
    """A TrackedObject implementation of the basic list."""

    def __init__(self, iterable: Iterable[Any] = ()) -> None:
        super().__init__(self.convert_iterable(iterable))

    def __setitem__(self, key: Any, value: Any) -> None:
        self.changed("__setitem__: %r=%r", key, value)
        super().__setitem__(key, self.convert(value, self))

    def __delitem__(self, key: Any) -> None:
        self.changed("__delitem__: %r", key)
        super().__delitem__(key)

    def append(self, item: Any) -> None:
        self.changed("append: %r", item)
        super().append(self.convert(item, self))

    def extend(self, iterable: Iterable[Any]) -> None:
        self.changed("extend: %r", iterable)
        super().extend(self.convert_iterable(iterable))

    def remove(self, value: Any) -> None:
        self.changed("remove: %r", value)
        return super().remove(value)

    def pop(self, index: int = -1) -> Any:  # type: ignore[override]
        self.changed("pop: %d", index)
        return super().pop(index)

    def sort(self, *, key: Any = None, reverse: bool = False) -> None:
        self.changed("sort")
        super().sort(key=key, reverse=reverse)
