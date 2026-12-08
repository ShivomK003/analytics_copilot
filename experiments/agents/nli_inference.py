from time import perf_counter

from sentence_transformers import CrossEncoder

MODEL_NAME = "cross-encoder/nli-deberta-v3-small"

start = perf_counter()

model = CrossEncoder(MODEL_NAME)

print("Model loading time:", perf_counter() - start)
print("Device:", model.device)
print("Label mapping:", model.model.config.id2label)

premise = "The proposed diffusion policy achieved a success rate of 59%."

hypotheses = [
    "The diffusion policy achieved a success rate of 59%.",
    "The diffusion policy achieved a success rate of 95%.",
    "The diffusion policy reduced inference latency by 30%.",
]

pairs = [(premise, hypothesis) for hypothesis in hypotheses]

start = perf_counter()

scores = model.predict(
    pairs,
    apply_softmax=True,
)

elapsed = perf_counter() - start

for hypothesis, score in zip(hypotheses, scores):
    print("\nHypothesis:", hypothesis)

    for idx, probability in enumerate(score):
        label = model.model.config.id2label[idx]
        print(f"{label}: {probability:.4f}")

    predicted_label = model.model.config.id2label[int(score.argmax())]

    print("Predicted label:", predicted_label)

print("\nInference time:", elapsed)
