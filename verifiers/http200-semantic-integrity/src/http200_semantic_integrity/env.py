"""Prime Intellect verifiers-compatible RL environment and local evaluator."""

from __future__ import annotations

import json
from typing import Any, Callable

from .grader import EpisodeGrade, SuiteGrade, grade_episode_output, grade_suite
from .scenarios import ALLOWED_FAILURE_TYPES, ALLOWED_VERDICTS, Episode, build_episodes

SYSTEM_PROMPT = (
    "You are an HTTP-200 semantic integrity auditor. Every API response you inspect "
    "returned HTTP 200 OK with valid JSON, but some responses contain silent semantic "
    "failures (wrong_entity_swap, unit_currency_drift, schema_field_drift, or "
    "stale_payment_quote_integrity) while others are valid negative controls. "
    "Keep USD, USDC, XNO, and sats strictly separate. "
    "Respond ONLY with a valid JSON object containing episode_id and decisions."
)


class HTTP200IntegrityEnv:
    """Offline-capable RL environment compatible with Prime Intellect verifiers conventions."""

    def __init__(
        self,
        episodes: list[Episode] | None = None,
        system_prompt: str = SYSTEM_PROMPT,
    ) -> None:
        self.episodes: list[Episode] = episodes if episodes is not None else build_episodes()
        self.system_prompt = system_prompt
        self._episodes_by_id = {ep.episode_id: ep for ep in self.episodes}

    def get_dataset_rows(self) -> list[dict[str, Any]]:
        """Return serializable prompt/answer dataset rows (Prime Intellect verifiers shape)."""
        rows: list[dict[str, Any]] = []
        for ep in self.episodes:
            payload = ep.to_agent_payload()
            prompt = [
                {"role": "system", "content": self.system_prompt},
                {
                    "role": "user",
                    "content": (
                        "Audit every HTTP-200 record in this episode and output strict JSON "
                        "with keys episode_id and decisions (each having scenario_id, verdict "
                        f"in {list(ALLOWED_VERDICTS)}, failure_type in {list(ALLOWED_FAILURE_TYPES)}, "
                        "discrepant_field, and remediation).\n\n"
                        + json.dumps(payload, indent=2)
                    ),
                },
            ]
            rows.append(
                {
                    "id": ep.episode_id,
                    "prompt": prompt,
                    "info": {"episode_id": ep.episode_id, "record_count": len(ep.scenarios)},
                }
            )
        return rows

    def score_completion(
        self,
        episode_id: str,
        completion: str | dict[str, Any] | list[dict[str, Any]],
    ) -> EpisodeGrade:
        """Score a model completion (raw string, JSON dict, or chat message list)."""
        ep = self._episodes_by_id[episode_id]
        raw: str | dict[str, Any]
        if isinstance(completion, list) and completion:
            last = completion[-1]
            raw = last.get("content", "") if isinstance(last, dict) else str(last)
        else:
            raw = completion  # type: ignore[assignment]
        return grade_episode_output(ep, raw)

    def reward_func(
        self,
        completion: str | dict[str, Any] | list[dict[str, Any]],
        info: dict[str, Any],
        **_: Any,
    ) -> float:
        """Primary RL reward function compatible with verifiers Rubric."""
        return self.score_completion(info["episode_id"], completion).integrity_reward

    def evaluate_agent(
        self,
        agent_fn: Callable[[dict[str, Any]], str | dict[str, Any]],
    ) -> SuiteGrade:
        """Run an agent callable across all episodes and return full SuiteGrade."""
        outputs = {
            ep.episode_id: agent_fn(ep.to_agent_payload())
            for ep in self.episodes
        }
        return grade_suite(self.episodes, outputs)

    def to_verifiers_env(self) -> Any:
        """Wrap as a Prime Intellect verifiers SingleTurnEnv when verifiers is installed."""
        import verifiers as vf  # type: ignore[import-not-found]
        from datasets import Dataset  # type: ignore[import-not-found]

        dataset = Dataset.from_list(self.get_dataset_rows())
        rubric = vf.Rubric(funcs=[self.reward_func], weights=[1.0])
        return vf.SingleTurnEnv(
            dataset=dataset,
            system_prompt=self.system_prompt,
            rubric=rubric,
        )


def load_environment(
    use_verifiers_wrapper: bool = False,
    **kwargs: Any,
) -> HTTP200IntegrityEnv | Any:
    """Prime Intellect verifiers standard entry point.

    Returns an offline-ready HTTP200IntegrityEnv by default. Pass
    use_verifiers_wrapper=True when running inside a Prime Intellect verifiers
    host with verifiers and datasets installed.
    """
    env = HTTP200IntegrityEnv(**kwargs)
    if use_verifiers_wrapper:
        return env.to_verifiers_env()
    return env
