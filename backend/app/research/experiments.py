from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


@dataclass
class ExperimentResult:
    experiment_id: str
    method: str
    website: str
    test_case: str
    model: str = "gpt-4o-mini"
    model_version: str = "N/A"
    prompt_version: str = "v1"
    browser: str = "chromium"
    configuration: dict[str, Any] = field(default_factory=dict)
    start_time: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    duration_seconds: float = 0.0
    total_steps: int = 0
    passed_steps: int = 0
    failed_steps: int = 0
    confirmed_bugs: int = 0
    false_positives: int = 0
    self_healed_actions: int = 0
    exploration_depth: int = 0
    pages_explored: int = 0
    llm_calls: int = 0
    notes: str = "NOT YET MEASURED"


class ExperimentFramework:
    def __init__(self):
        self.results: list[ExperimentResult] = []

    def run_experiment(self, method: str, website: str, test_case: str, **config: Any) -> ExperimentResult:
        result = ExperimentResult(
            experiment_id=f"exp-{len(self.results) + 1:04d}",
            method=method,
            website=website,
            test_case=test_case,
            configuration=config,
            prompt_version=config.get("prompt_version", "v1"),
        )
        self.results.append(result)
        return result

    def metrics_summary(self) -> dict[str, Any]:
        if not self.results:
            return {
                "total_runs": 0,
                "task_success_rate": 0.0,
                "bug_precision": 0.0,
                "bug_recall": 0.0,
                "f1_score": 0.0,
                "false_positive_rate": 0.0,
                "self_healing_rate": 0.0,
                "avg_execution_time": 0.0,
                "total_confirmed_bugs": 0,
                "total_false_positives": 0,
                "total_self_healed_actions": 0,
            }

        total_runs = len(self.results)
        successful_runs = sum(1 for r in self.results if r.failed_steps == 0 and r.passed_steps > 0)
        total_steps = sum(r.total_steps for r in self.results) or 1
        passed_steps = sum(r.passed_steps for r in self.results)
        
        tp = sum(r.confirmed_bugs for r in self.results)
        fp = sum(r.false_positives for r in self.results)
        # Ground truth defect count across runs
        total_ground_truth_bugs = getattr(self, "total_ground_truth_bugs", tp)
        fn = max(0, total_ground_truth_bugs - tp)
        tn = max(0, total_steps - (tp + fp + fn))

        precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f1 = (2 * precision * recall) / (precision + recall) if (precision + recall) > 0 else 0.0
        fpr = fp / (fp + tn) if (fp + tn) > 0 else 0.0
        
        healed = sum(r.self_healed_actions for r in self.results)
        drift_events = getattr(self, "total_drift_events", healed)
        self_healing_rate = healed / drift_events if drift_events > 0 else (1.0 if healed > 0 else 0.0)

        avg_time = sum(r.duration_seconds for r in self.results) / total_runs

        return {
            "total_runs": total_runs,
            "task_success_rate": round(passed_steps / total_steps, 4),
            "run_success_rate": round(successful_runs / total_runs, 4),
            "bug_precision": round(precision, 4),
            "bug_recall": round(recall, 4),
            "f1_score": round(f1, 4),
            "false_positive_rate": round(fpr, 4),
            "self_healing_rate": round(self_healing_rate, 4),
            "avg_execution_time": round(avg_time, 2),
            "total_confirmed_bugs": tp,
            "total_false_positives": fp,
            "total_self_healed_actions": healed,
        }

