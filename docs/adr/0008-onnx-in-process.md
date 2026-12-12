# 0008 Model runs inside the API

- Context: the decision has a latency target under 100 ms.
- Decision: export the model to ONNX and load it in the scoring process.
- Alternatives: a separate model server adds a network call and another thing that can fail.
- Consequences: a new model needs a new deployment, and every replica holds a copy.
