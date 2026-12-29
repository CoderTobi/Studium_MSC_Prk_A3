import pytest
from pydantic import ValidationError

from shopping_list.models import (
    BATCH_MAX_ITEMS,
    ITEM_NAME_MAX_LENGTH,
    AIHealth,
    AILatency,
    AITokenUsage,
    HealthResponse,
    ItemSource,
    NewItem,
    NewItemBatch,
    RecommendationRequest,
)


def test_items_are_manual_by_default():
    assert NewItem(name="Milk").source == ItemSource.MANUAL


def test_ai_items_are_recognizable():
    assert NewItem(name="Milk", source="ai_recommendation").source == ItemSource.AI_RECOMMENDATION


def test_item_name_is_trimmed():
    assert NewItem(name="  Milk ").name == "Milk"


@pytest.mark.parametrize("name", ["", "   ", "\n", None, 5, ["Milk"]])
def test_invalid_item_name(name):
    with pytest.raises(ValidationError):
        NewItem(name=name)


def test_item_name_length_limit():
    longest = "a" * ITEM_NAME_MAX_LENGTH

    assert NewItem(name=longest).name == longest
    with pytest.raises(ValidationError):
        NewItem(name=longest + "a")


def test_unknown_source_is_rejected():
    with pytest.raises(ValidationError):
        NewItem(name="Milk", source="hacker")


@pytest.mark.parametrize(
    ("model", "body"),
    [
        (NewItem, {"name": "Milk"}),
        (NewItemBatch, {"items": [{"name": "Milk"}]}),
        (RecommendationRequest, {"prompt": "pasta"}),
    ],
)
def test_unknown_fields_are_rejected(model, body):
    model.model_validate(body)
    with pytest.raises(ValidationError):
        model.model_validate(body | {"uid": "victim"})


def test_batch_size_limit():
    items = [{"name": "Milk"}] * BATCH_MAX_ITEMS

    assert len(NewItemBatch.model_validate({"items": items}).items) == BATCH_MAX_ITEMS
    with pytest.raises(ValidationError):
        NewItemBatch.model_validate({"items": [*items, {"name": "Milk"}]})


def test_prompt_must_be_a_string():
    with pytest.raises(ValidationError):
        RecommendationRequest(prompt=5)


def test_health_is_camel_case_in_json():
    health = HealthResponse(
        uptime_seconds=5,
        ai=AIHealth(
            enabled=True,
            available=None,
            latency_ms=AILatency(last=1, average=2),
            tokens=AITokenUsage(prompt=3, output=4, total=7),
            error_rate=0.5,
        ),
    )

    assert health.model_dump(by_alias=True) == {
        "status": "ok",
        "uptimeSeconds": 5,
        "ai": {
            "enabled": True,
            "available": None,
            "latencyMs": {"last": 1, "average": 2},
            "tokens": {"prompt": 3, "output": 4, "total": 7},
            "errorRate": 0.5,
        },
    }
