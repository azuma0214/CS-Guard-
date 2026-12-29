"""Run via stdin inside the built API image: the few-shot prompt version must be buildable. No network."""
from app.adapters.llm.mock import MockLLMAdapter
from app.core.judge import LLMJudge, load_few_shot

examples = load_few_shot()
judge = LLMJudge(MockLLMAdapter([]), few_shot=True)
assert examples and judge.few_shot, "data/judge/few_shot.json is missing from the image"
assert judge.version.startswith("llm-judge-v1-fs+"), judge.version
print(f"few-shot ok: {len(examples)} examples, {judge.version}")
