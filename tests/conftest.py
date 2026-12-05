"""Fixtures for the Home Assistant tests (pytest-homeassistant-custom-component)."""

import pytest


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Load custom_components/ in every test."""
    yield


@pytest.fixture
def expected_lingering_timers() -> bool:
    """The MQTT component of HA leaves a periodic timer behind in tests."""
    return True
