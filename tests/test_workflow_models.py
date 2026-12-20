import importlib

from agents import workflow


def test_default_model_candidates_are_known_available_models(monkeypatch):
    monkeypatch.delenv("GEMINI_MODELS", raising=False)
    importlib.reload(workflow)

    assert workflow.MODEL_CANDIDATES == [
        "gemini-3.5-flash",
        "gemini-3.5-flash-lite",
    ]


def test_model_candidates_can_be_overridden(monkeypatch):
    monkeypatch.setenv("GEMINI_MODELS", "custom-model")
    importlib.reload(workflow)

    assert workflow.MODEL_CANDIDATES == ["custom-model"]
