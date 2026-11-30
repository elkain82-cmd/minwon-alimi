import importlib

import pytest

LAYERS = ["src.domain", "src.ports", "src.usecases", "src.infrastructure", "src.entrypoints"]


@pytest.mark.parametrize("module", LAYERS)
def test_layer_is_importable(module):
    assert importlib.import_module(module)
