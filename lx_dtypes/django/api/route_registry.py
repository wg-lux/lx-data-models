"""Structural route registration contracts shared by the lx_dtypes API modules.

Each ``register_*_routes`` function asks only for the capabilities it uses, so a
host may pass a :class:`ninja.NinjaAPI`, a :class:`ninja.Router` where it offers
those methods, or a lightweight test registry. ``lx_dtypes.django.api.main``
passes a real ``NinjaAPI``, so Pyright checks django-ninja's own annotations
against these protocols at every registration call.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol, TypeVar

from django.http import HttpRequest, HttpResponse

RouteHandler = TypeVar("RouteHandler", bound=Callable[..., object])


class RouteDecorator(Protocol):
    """Registers a handler and returns it unchanged, preserving its signature."""

    def __call__(self, func: RouteHandler, /) -> RouteHandler: ...


class ReadRoutes(Protocol):
    def get(self, path: str, /) -> RouteDecorator: ...


class ReadWriteRoutes(ReadRoutes, Protocol):
    def post(self, path: str, /) -> RouteDecorator: ...

    def patch(self, path: str, /) -> RouteDecorator: ...

    def delete(self, path: str, /) -> RouteDecorator: ...


class ResponseRoutes(ReadRoutes, Protocol):
    """Routes that declare response schemas and build explicit responses."""

    def post(self, path: str, /, *, response: object = ...) -> RouteDecorator: ...

    def create_response(
        self, request: HttpRequest, data: object, *, status: int
    ) -> HttpResponse: ...


__all__ = [
    "ReadRoutes",
    "ReadWriteRoutes",
    "ResponseRoutes",
    "RouteDecorator",
    "RouteHandler",
]
