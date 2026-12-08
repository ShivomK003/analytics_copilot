from unittest.mock import Mock

import numpy as np
import pytest

from experiments.agents.nli_experiment import (
    build_premise,
    decode_predictions,
    prepare_pairs,
    run_inference,
)

# ---------------------------------
# build_premise
# ---------------------------------


def test_single_abstract():
    evidence = [{"source_id": "S1", "abstract": "First abstract."}]

    assert build_premise(evidence) == "First abstract."


def test_multiple_abstracts():
    evidence = [
        {"source_id": "S1", "abstract": "First abstract."},
        {"source_id": "S2", "abstract": "Second abstract."},
    ]

    assert build_premise(evidence) == ("First abstract.\n\nSecond abstract.")


def test_preserves_evidence_order():
    evidence = [
        {"source_id": "S3", "abstract": "Third abstract."},
        {"source_id": "S1", "abstract": "First abstract."},
        {"source_id": "S2", "abstract": "Second abstract."},
    ]

    assert build_premise(evidence) == (
        "Third abstract.\n\nFirst abstract.\n\nSecond abstract."
    )


def test_no_trailing_separator():
    evidence = [{"abstract": "Valid abstract."}]

    assert not build_premise(evidence).endswith("\n\n")


def test_source_ids_excluded():
    evidence = [{"source_id": "S1", "abstract": "Valid abstract."}]

    assert "S1" not in build_premise(evidence)


def test_empty_evidence():
    with pytest.raises(ValueError):
        build_premise([])


@pytest.mark.parametrize("abstract", ["", " ", "\n", "\t", " \n\t "])
def test_blank_abstract(abstract):
    with pytest.raises(ValueError):
        build_premise([{"abstract": abstract}])


def test_blank_second_abstract():
    evidence = [
        {"abstract": "Valid abstract."},
        {"abstract": ""},
    ]

    with pytest.raises(ValueError, match="entry 2"):
        build_premise(evidence)


def test_preserves_original_abstract():
    abstract = "  Original abstract.\n"

    assert build_premise([{"abstract": abstract}]) == abstract


# ---------------------------------
# prepare_pairs
# ---------------------------------


def test_single_pair():
    dataset = [
        {
            "evidence": [{"abstract": "Abstract."}],
            "claim": "Claim.",
        }
    ]

    assert prepare_pairs(dataset) == [("Abstract.", "Claim.")]


def test_multiple_pairs():
    dataset = [
        {
            "evidence": [{"abstract": "Abstract A."}],
            "claim": "Claim A.",
        },
        {
            "evidence": [{"abstract": "Abstract B."}],
            "claim": "Claim B.",
        },
    ]

    assert prepare_pairs(dataset) == [
        ("Abstract A.", "Claim A."),
        ("Abstract B.", "Claim B."),
    ]


def test_multi_source_pair():
    dataset = [
        {
            "evidence": [
                {"abstract": "Abstract A."},
                {"abstract": "Abstract B."},
            ],
            "claim": "Combined claim.",
        }
    ]

    assert prepare_pairs(dataset) == [("Abstract A.\n\nAbstract B.", "Combined claim.")]


def test_empty_dataset():
    assert prepare_pairs([]) == []


@pytest.mark.parametrize("claim", ["", " ", "\n", "\t", " \n\t "])
def test_blank_claim(claim):
    dataset = [
        {
            "evidence": [{"abstract": "Valid abstract."}],
            "claim": claim,
        }
    ]

    with pytest.raises(ValueError):
        prepare_pairs(dataset)


def test_empty_evidence_propagates_error():
    dataset = [
        {
            "evidence": [],
            "claim": "Valid claim.",
        }
    ]

    with pytest.raises(ValueError):
        prepare_pairs(dataset)


def test_blank_abstract_propagates_error():
    dataset = [
        {
            "evidence": [{"abstract": ""}],
            "claim": "Valid claim.",
        }
    ]

    with pytest.raises(ValueError):
        prepare_pairs(dataset)


def test_preserves_original_claim():
    claim = "  Original claim.\n"

    dataset = [
        {
            "evidence": [{"abstract": "Abstract."}],
            "claim": claim,
        }
    ]

    assert prepare_pairs(dataset) == [("Abstract.", claim)]


def test_expected_label_not_included():
    dataset = [
        {
            "id": "nli_001",
            "category": "factual_accuracy",
            "evidence": [{"abstract": "Abstract."}],
            "claim": "Claim.",
            "expected_label": "entailment",
        }
    ]

    assert prepare_pairs(dataset) == [("Abstract.", "Claim.")]


@pytest.fixture
def mock_nli_model():
    model = Mock()
    model.predict.return_value = np.array(
        [
            [0.01, 0.98, 0.01],
            [0.95, 0.02, 0.03],
        ]
    )
    return model


@pytest.fixture
def inference_pairs():
    return [
        ("Abstract A.", "Claim A."),
        ("Abstract B.", "Claim B."),
    ]


def test_run_inference_returns_array(mock_nli_model, inference_pairs):
    scores, _elapsed = run_inference(mock_nli_model, inference_pairs)

    assert isinstance(scores, np.ndarray)
    assert scores.shape == (2, 3)


def test_run_inference_preserves_scores(mock_nli_model, inference_pairs):
    scores, _ = run_inference(mock_nli_model, inference_pairs)

    np.testing.assert_array_equal(
        scores,
        mock_nli_model.predict.return_value,
    )


def test_run_inference_returns_elapsed_time(mock_nli_model, inference_pairs):
    _, elapsed = run_inference(mock_nli_model, inference_pairs)

    assert isinstance(elapsed, float)
    assert elapsed >= 0


def test_run_inference_default_batch_size(mock_nli_model, inference_pairs):
    run_inference(mock_nli_model, inference_pairs)

    assert mock_nli_model.predict.call_args.kwargs["batch_size"] == 16


def test_run_inference_custom_batch_size(mock_nli_model, inference_pairs):
    run_inference(mock_nli_model, inference_pairs, batch_size=4)

    assert mock_nli_model.predict.call_args.kwargs["batch_size"] == 4


def test_run_inference_enables_softmax(mock_nli_model, inference_pairs):
    run_inference(mock_nli_model, inference_pairs)

    assert mock_nli_model.predict.call_args.kwargs["apply_softmax"] is True


def test_run_inference_passes_pairs(mock_nli_model, inference_pairs):
    run_inference(mock_nli_model, inference_pairs)

    mock_nli_model.predict.assert_called_once()
    assert mock_nli_model.predict.call_args.args[0] == inference_pairs


def test_run_inference_converts_list_to_array(mock_nli_model, inference_pairs):
    mock_nli_model.predict.return_value = [
        [0.01, 0.98, 0.01],
        [0.95, 0.02, 0.03],
    ]

    scores, _ = run_inference(mock_nli_model, inference_pairs)

    assert isinstance(scores, np.ndarray)
    assert scores.shape == (2, 3)


@pytest.mark.parametrize("batch_size", [0, -1, -16])
def test_run_inference_invalid_batch_size(mock_nli_model, inference_pairs, batch_size):
    with pytest.raises(ValueError):
        run_inference(
            mock_nli_model,
            inference_pairs,
            batch_size=batch_size,
        )

    mock_nli_model.predict.assert_not_called()


def test_run_inference_empty_pairs(mock_nli_model):
    with pytest.raises(ValueError):
        run_inference(mock_nli_model, [])

    mock_nli_model.predict.assert_not_called()


def test_run_inference_propagates_model_error(mock_nli_model, inference_pairs):
    mock_nli_model.predict.side_effect = RuntimeError("Inference failed")

    with pytest.raises(RuntimeError, match="Inference failed"):
        run_inference(mock_nli_model, inference_pairs)


@pytest.fixture
def nli_label_mapping():
    return {
        0: "contradiction",
        1: "entailment",
        2: "neutral",
    }


@pytest.mark.parametrize(
    "scores, expected_label",
    [
        ([0.98, 0.01, 0.01], "contradiction"),
        ([0.01, 0.98, 0.01], "entailment"),
        ([0.01, 0.01, 0.98], "neutral"),
    ],
)
def test_decode_predicted_label(scores, expected_label, nli_label_mapping):
    predictions = decode_predictions(
        np.array([scores]),
        nli_label_mapping,
    )

    assert predictions[0]["predicted_label"] == expected_label


def test_decode_confidence(nli_label_mapping):
    predictions = decode_predictions(
        np.array([[0.02, 0.95, 0.03]]),
        nli_label_mapping,
    )

    assert predictions[0]["confidence"] == pytest.approx(0.95)


def test_decode_all_probabilities(nli_label_mapping):
    predictions = decode_predictions(
        np.array([[0.02, 0.95, 0.03]]),
        nli_label_mapping,
    )

    assert predictions[0]["probabilities"] == pytest.approx(
        {
            "contradiction": 0.02,
            "entailment": 0.95,
            "neutral": 0.03,
        }
    )


def test_decode_native_python_floats(nli_label_mapping):
    scores = np.array(
        [[0.02, 0.95, 0.03]],
        dtype=np.float32,
    )

    prediction = decode_predictions(scores, nli_label_mapping)[0]

    assert type(prediction["confidence"]) is float

    for probability in prediction["probabilities"].values():
        assert type(probability) is float


def test_decode_preserves_order(nli_label_mapping):
    scores = np.array(
        [
            [0.01, 0.98, 0.01],
            [0.01, 0.01, 0.98],
            [0.98, 0.01, 0.01],
        ]
    )

    predictions = decode_predictions(scores, nli_label_mapping)

    assert [prediction["predicted_label"] for prediction in predictions] == [
        "entailment",
        "neutral",
        "contradiction",
    ]


def test_decode_alternative_label_mapping():
    mapping = {
        0: "neutral",
        1: "contradiction",
        2: "entailment",
    }

    predictions = decode_predictions(
        np.array([[0.01, 0.02, 0.97]]),
        mapping,
    )

    assert predictions[0]["predicted_label"] == "entailment"

    assert predictions[0]["probabilities"] == pytest.approx(
        {
            "neutral": 0.01,
            "contradiction": 0.02,
            "entailment": 0.97,
        }
    )


def test_decode_return_structure(nli_label_mapping):
    predictions = decode_predictions(
        np.array([[0.01, 0.98, 0.01]]),
        nli_label_mapping,
    )

    assert isinstance(predictions, list)

    assert set(predictions[0]) == {
        "predicted_label",
        "confidence",
        "probabilities",
    }


def test_decode_empty_scores(nli_label_mapping):
    scores = np.empty((0, 3))

    assert decode_predictions(scores, nli_label_mapping) == []


@pytest.mark.parametrize(
    "shape",
    [(3,), (1, 2, 3), ()],
)
def test_decode_invalid_dimensions(shape, nli_label_mapping):
    scores = np.zeros(shape)

    with pytest.raises(ValueError):
        decode_predictions(scores, nli_label_mapping)


@pytest.mark.parametrize("columns", [0, 1, 2, 4])
def test_decode_invalid_column_count(columns, nli_label_mapping):
    scores = np.zeros((2, columns))

    with pytest.raises(ValueError):
        decode_predictions(scores, nli_label_mapping)


def test_decode_does_not_modify_scores(nli_label_mapping):
    scores = np.array([[0.01, 0.98, 0.01]])
    original = scores.copy()

    decode_predictions(scores, nli_label_mapping)

    np.testing.assert_array_equal(scores, original)


def test_decode_tied_scores(nli_label_mapping):
    scores = np.array([[0.45, 0.45, 0.10]])

    predictions = decode_predictions(scores, nli_label_mapping)

    assert predictions[0]["predicted_label"] == "contradiction"
    assert predictions[0]["confidence"] == pytest.approx(0.45)


import json

from experiments.agents.nli_experiment import (
    build_prediction_records,
    calculate_category_metrics,
    calculate_classification_metrics,
    calculate_verification_metrics,
    collect_misclassifications,
    evaluate_model,
    save_results,
    validate_labels,
)


@pytest.fixture
def metric_labels():
    return (
        [
            "entailment",
            "entailment",
            "contradiction",
            "contradiction",
            "neutral",
            "neutral",
        ],
        [
            "entailment",
            "neutral",
            "contradiction",
            "entailment",
            "neutral",
            "contradiction",
        ],
    )


@pytest.fixture
def evaluation_dataset():
    return [
        {
            "id": "nli_001",
            "category": "factual_accuracy",
            "evidence": [{"abstract": "Accuracy was 90%."}],
            "claim": "Accuracy was 90%.",
            "expected_label": "entailment",
        },
        {
            "id": "nli_002",
            "category": "numerical_accuracy",
            "evidence": [{"abstract": "Accuracy was 90%."}],
            "claim": "Accuracy was 80%.",
            "expected_label": "contradiction",
        },
        {
            "id": "nli_003",
            "category": "numerical_accuracy",
            "evidence": [{"abstract": "Recall was 70%."}],
            "claim": "Recall was 60%.",
            "expected_label": "contradiction",
        },
    ]


@pytest.fixture
def evaluation_predictions():
    return [
        {
            "predicted_label": "entailment",
            "confidence": 0.9,
            "probabilities": {
                "entailment": 0.9,
                "contradiction": 0.05,
                "neutral": 0.05,
            },
        },
        {
            "predicted_label": "contradiction",
            "confidence": 0.8,
            "probabilities": {
                "entailment": 0.1,
                "contradiction": 0.8,
                "neutral": 0.1,
            },
        },
        {
            "predicted_label": "entailment",
            "confidence": 0.7,
            "probabilities": {
                "entailment": 0.7,
                "contradiction": 0.2,
                "neutral": 0.1,
            },
        },
    ]


# Label validation


def test_valid_labels():
    assert validate_labels(["entailment"], ["neutral"]) is None


@pytest.mark.parametrize(
    "expected,predicted",
    [
        ([], []),
        ([], ["entailment"]),
        (["entailment"], []),
        (["entailment"], ["neutral", "neutral"]),
        (["invalid"], ["entailment"]),
        (["entailment"], ["invalid"]),
    ],
)
def test_invalid_labels(expected, predicted):
    with pytest.raises(ValueError):
        validate_labels(expected, predicted)


# Classification metrics


def test_classification_accuracy(metric_labels):
    result = calculate_classification_metrics(*metric_labels)

    assert result["total_examples"] == 6
    assert result["correct_predictions"] == 3
    assert result["accuracy"] == pytest.approx(0.5)


def test_classification_macro_f1(metric_labels):
    result = calculate_classification_metrics(*metric_labels)

    assert result["macro_f1"] == pytest.approx(0.5)


def test_classification_confusion_matrix(metric_labels):
    result = calculate_classification_metrics(*metric_labels)

    assert result["confusion_matrix"] == {
        "labels": [
            "entailment",
            "contradiction",
            "neutral",
        ],
        "matrix": [
            [1, 0, 1],
            [1, 1, 0],
            [0, 1, 1],
        ],
    }


def test_classification_per_class(metric_labels):
    result = calculate_classification_metrics(*metric_labels)

    for metrics in result["per_class"].values():
        assert metrics["precision"] == pytest.approx(0.5)
        assert metrics["recall"] == pytest.approx(0.5)
        assert metrics["f1-score"] == pytest.approx(0.5)
        assert metrics["support"] == 2


def test_classification_perfect_predictions():
    labels = ["entailment", "contradiction", "neutral"]

    result = calculate_classification_metrics(labels, labels)

    assert result["accuracy"] == 1.0
    assert result["macro_f1"] == 1.0


def test_classification_missing_classes():
    result = calculate_classification_metrics(
        ["entailment"],
        ["entailment"],
    )

    assert result["accuracy"] == 1.0
    assert result["macro_f1"] == pytest.approx(1 / 3)
    assert result["per_class"]["neutral"]["support"] == 0
    assert result["per_class"]["neutral"]["f1-score"] == 0


def test_classification_serializable(metric_labels):
    result = calculate_classification_metrics(*metric_labels)

    json.dumps(result, allow_nan=False)


# Verification metrics


def test_verification_counts(metric_labels):
    result = calculate_verification_metrics(*metric_labels)

    assert result["supported_claims"] == 2
    assert result["unsupported_claims"] == 4
    assert result["false_acceptances"] == 1
    assert result["false_rejections"] == 1


def test_verification_rates(metric_labels):
    result = calculate_verification_metrics(*metric_labels)

    assert result["false_acceptance_rate"] == 0.25
    assert result["false_rejection_rate"] == 0.5
    assert result["verification_accuracy"] == pytest.approx(4 / 6)


def test_verification_neutral_contradiction_equivalence():
    result = calculate_verification_metrics(
        ["neutral", "contradiction"],
        ["contradiction", "neutral"],
    )

    assert result["verification_accuracy"] == 1.0
    assert result["false_acceptances"] == 0


def test_verification_no_supported_claims():
    result = calculate_verification_metrics(
        ["neutral"],
        ["entailment"],
    )

    assert result["false_rejection_rate"] is None
    assert result["false_acceptance_rate"] == 1.0


def test_verification_no_unsupported_claims():
    result = calculate_verification_metrics(
        ["entailment"],
        ["neutral"],
    )

    assert result["false_acceptance_rate"] is None
    assert result["false_rejection_rate"] == 1.0


def test_verification_perfect_predictions():
    labels = ["entailment", "neutral", "contradiction"]

    result = calculate_verification_metrics(labels, labels)

    assert result["verification_accuracy"] == 1.0
    assert result["false_acceptance_rate"] == 0
    assert result["false_rejection_rate"] == 0


# Category metrics


def test_category_metrics(evaluation_dataset):
    result = calculate_category_metrics(
        evaluation_dataset,
        ["entailment", "contradiction", "entailment"],
    )

    assert result["factual_accuracy"] == {
        "total": 1,
        "correct": 1,
        "incorrect": 0,
        "accuracy": 1.0,
    }

    assert result["numerical_accuracy"] == {
        "total": 2,
        "correct": 1,
        "incorrect": 1,
        "accuracy": 0.5,
    }


def test_category_order(evaluation_dataset):
    result = calculate_category_metrics(
        evaluation_dataset,
        ["entailment", "contradiction", "entailment"],
    )

    assert list(result) == [
        "factual_accuracy",
        "numerical_accuracy",
    ]


def test_category_empty_dataset():
    with pytest.raises(ValueError):
        calculate_category_metrics([], [])


def test_category_length_mismatch(evaluation_dataset):
    with pytest.raises(ValueError):
        calculate_category_metrics(
            evaluation_dataset,
            ["entailment"],
        )


def test_category_invalid_prediction(evaluation_dataset):
    with pytest.raises(ValueError):
        calculate_category_metrics(
            evaluation_dataset,
            ["entailment", "invalid", "neutral"],
        )


# Prediction records


def test_prediction_records(
    evaluation_dataset,
    evaluation_predictions,
):
    records = build_prediction_records(
        evaluation_dataset,
        evaluation_predictions,
    )

    assert len(records) == 3
    assert records[0]["id"] == "nli_001"
    assert records[0]["correct"] is True
    assert records[2]["correct"] is False


def test_prediction_records_preserve_evidence(
    evaluation_dataset,
    evaluation_predictions,
):
    records = build_prediction_records(
        evaluation_dataset,
        evaluation_predictions,
    )

    assert records[0]["evidence"] == evaluation_dataset[0]["evidence"]
    assert records[0]["claim"] == evaluation_dataset[0]["claim"]


def test_prediction_records_false_acceptance(
    evaluation_dataset,
    evaluation_predictions,
):
    records = build_prediction_records(
        evaluation_dataset,
        evaluation_predictions,
    )

    assert records[2]["false_acceptance"] is True
    assert records[2]["false_rejection"] is False


def test_prediction_records_false_rejection(
    evaluation_dataset,
    evaluation_predictions,
):
    evaluation_predictions[0]["predicted_label"] = "neutral"

    records = build_prediction_records(
        evaluation_dataset,
        evaluation_predictions,
    )

    assert records[0]["false_rejection"] is True
    assert records[0]["false_acceptance"] is False


def test_prediction_records_length_mismatch(
    evaluation_dataset,
    evaluation_predictions,
):
    with pytest.raises(ValueError):
        build_prediction_records(
            evaluation_dataset,
            evaluation_predictions[:1],
        )


def test_collect_misclassifications(
    evaluation_dataset,
    evaluation_predictions,
):
    records = build_prediction_records(
        evaluation_dataset,
        evaluation_predictions,
    )

    errors = collect_misclassifications(records)

    assert len(errors) == 1
    assert errors[0]["id"] == "nli_003"


def test_collect_no_misclassifications():
    assert (
        collect_misclassifications(
            [
                {"correct": True},
                {"correct": True},
            ]
        )
        == []
    )


# Orchestration


@pytest.fixture
def mocked_cross_encoder(monkeypatch):
    model = Mock()

    model.device = "cpu"
    model.max_length = 512

    model.model.config.id2label = {
        0: "contradiction",
        1: "entailment",
        2: "neutral",
    }

    model.predict.return_value = np.array(
        [
            [0.05, 0.90, 0.05],
            [0.80, 0.10, 0.10],
            [0.20, 0.70, 0.10],
        ]
    )

    constructor = Mock(return_value=model)

    monkeypatch.setattr(
        "experiments.agents.nli_experiment.CrossEncoder",
        constructor,
    )

    return constructor, model


def test_evaluate_model(
    evaluation_dataset,
    mocked_cross_encoder,
):
    result = evaluate_model(
        "test-model",
        evaluation_dataset,
    )

    assert result["classification_metrics"]["accuracy"] == pytest.approx(2 / 3)
    assert result["verification_metrics"]["false_acceptances"] == 1
    assert len(result["predictions"]) == 3
    assert len(result["misclassifications"]) == 1


def test_evaluate_model_configuration(
    evaluation_dataset,
    mocked_cross_encoder,
):
    constructor, model = mocked_cross_encoder

    result = evaluate_model(
        "test-model",
        evaluation_dataset,
        batch_size=4,
        device="cpu",
    )

    constructor.assert_called_once_with(
        "test-model",
        device="cpu",
    )

    assert result["model"]["batch_size"] == 4
    assert result["model"]["device"] == "cpu"
    assert result["model"]["max_length"] == 512

    assert model.predict.call_args.kwargs["batch_size"] == 4


def test_evaluate_model_invalid_mapping(
    evaluation_dataset,
    mocked_cross_encoder,
):
    _, model = mocked_cross_encoder

    model.model.config.id2label = {
        0: "LABEL_0",
        1: "LABEL_1",
        2: "LABEL_2",
    }

    with pytest.raises(ValueError, match="label mapping"):
        evaluate_model("test-model", evaluation_dataset)

    model.predict.assert_not_called()


def test_evaluate_model_empty_dataset(mocked_cross_encoder):
    constructor, _ = mocked_cross_encoder

    with pytest.raises(ValueError):
        evaluate_model("test-model", [])

    constructor.assert_not_called()


def test_evaluate_model_serializable(
    evaluation_dataset,
    mocked_cross_encoder,
):
    result = evaluate_model(
        "test-model",
        evaluation_dataset,
    )

    json.dumps(result, allow_nan=False)


# Persistence


def test_save_results(tmp_path):
    path = tmp_path / "results" / "test.json"

    results = {
        "accuracy": 0.9,
        "model": "test-model",
    }

    save_results(results, path)

    assert path.exists()

    with path.open(encoding="utf-8") as file:
        assert json.load(file) == results


def test_save_results_overwrites(tmp_path):
    path = tmp_path / "test.json"

    save_results({"accuracy": 0.5}, path)
    save_results({"accuracy": 0.9}, path)

    with path.open(encoding="utf-8") as file:
        assert json.load(file) == {"accuracy": 0.9}
