"""Ensure Django app registry is initialized when running bare pytest without pytest-django."""

import os

import django


def pytest_configure() -> None:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    django.setup()
