"""Workflow engine: deterministic stage control, parallelism, resume."""

from __future__ import annotations

import asyncio
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from research_agent.agents.aa_agent import AAAgentExecutor
from research_agent.agents.ea_agent import EAAgentExecutor
from research_agent.agents.main_agent import MainAgentExecutor
from research_agent.agents.sa_agent import SAAgentExecutor
from research_agent.artifacts.registry import ArtifactRegistry
from research_agent.config import load_workflow_config
from research_agent.logging.session_logger import SessionLogger
from research_agent.runtime.agent_runtime import DefaultAgentRuntime
from research_agent.search.router import SearchProviderRouter
from research_agent.workflow.state_machine import StateMachine
from research_agent.workflow.termination import decide_termination
from research_agent.workspace.manager import WorkspaceManager
from research_agent.workspace.paths import SessionPaths


class WorkflowEngine:
    def __init__(
        self,
        *,
        runtime: DefaultAgentRuntime,
        workspace: WorkspaceManager,
        provider_name: str = "local_qwen",
        max_rounds: int | None = None,
        workflow_config: dict[str, Any] | None = None,
    ) -> None:
        self.runtime = runtime
        self.workspace = workspace
        self.provider_name = provider_name
        self.cfg = workflow_config or load_workflow_config()
        wf = self.cfg.get("workflow") or {}
        self.max_rounds = max_rounds or int(wf.get("max_rounds", 5))
        self.retry_max = int((wf.get("retry") or {}).get("max_attempts", 2))
        self.exec_cfg = wf.get("execution") or {}
        self.saturation_cfg = wf.get("saturation") or {}

        self.search = SearchProviderRouter()
        self.main = MainAgentExecutor(runtime, provider_name)
        self.aa = AAAgentExecutor(runtime, provider_name)
        self.sa = SAAgentExecutor(runtime, self.search, provider_name)
        self.ea = EAAgentExecutor(runtime, provider_name)

    async def run_session(self, goal: str, *, task_id: str | None = None) -> SessionPaths:
        paths = self.workspace.create_session(goal, task_id=task_id)
        logger = SessionLogger(paths.logs)
        registry = ArtifactRegistry(paths.state / "artifact_registry.yaml")
        sm = StateMachine("SessionInit")
        self._persist(paths, sm, round_id=0)
        logger.workflow.info("Session created at %s", paths.root)

        try:
            # Brief
            sm.transition("BriefReady")
            self._persist(paths, sm, round_id=0)
            await self._with_retry(
                paths,
                stage="brief",
                agent_instance_id="main_brief",
                round_id=0,
                coro_factory=lambda: self.main.generate_brief(paths, goal),
            )
            registry.register(
                {
                    "task_id": paths.root.name,
                    "round_id": 0,
                    "agent_id": "main",
                    "artifact_type": "research_brief",
                    "path": str(paths.session / "research_brief.md"),
                    "status": "ok",
                    "created_at": datetime.now().isoformat(),
                }
            )

            incremental: list[dict[str, Any]] | None = None
            historical_tasks: list[dict[str, Any]] = []
            last_review: dict[str, Any] = {}
            last_new_evidence = 0
            conclusions = ""
            open_questions = ""
            final_version = 1

            sm.transition("RoundStart")
            self._persist(paths, sm, round_id=0)

            for round_id in range(1, self.max_rounds + 1):
                if sm.state != "RoundStart":
                    sm.transition("RoundStart")
                sm.transition("AAPlanning")
                self.workspace.prepare_round(paths, round_id)
                self._persist(paths, sm, round_id=round_id)
                logger.workflow.info("=== Round %s start ===", round_id)

                # AA planning
                plan_cfg = self.exec_cfg.get("aa_planning") or {}
                perspectives = plan_cfg.get("perspectives") or [
                    "technical_completeness",
                    "critical_analysis",
                    "forward_looking",
                ]
                n = int(plan_cfg.get("instances") or len(perspectives))
                perspectives = perspectives[:n]
                plan = await self._with_retry(
                    paths,
                    stage="aa_planning",
                    agent_instance_id="AA-TEAM",
                    round_id=round_id,
                    coro_factory=lambda: self.aa.run_planning(
                        paths,
                        round_id=round_id,
                        perspectives=perspectives,
                        incremental_tasks=incremental,
                    ),
                )
                tasks = plan.get("tasks") or []
                historical_tasks.extend(tasks)

                # SA research (parallel)
                sm.transition("SAResearch")
                self._persist(paths, sm, round_id=round_id)
                sa_cfg = self.exec_cfg.get("sa_research") or {}
                max_sa = int(sa_cfg.get("max_instances") or 4)
                per_q = int(sa_cfg.get("results_per_query") or 5)
                assignments = self.main.choose_sa_teams(tasks, max_instances=max_sa)

                evidence_before = len(list(paths.evidence.glob("E*.yaml")))
                counter = evidence_before + 1

                async def _run_sa(asg: dict[str, Any], start: int) -> dict[str, Any]:
                    return await self.sa.run_assignment(
                        paths,
                        round_id=round_id,
                        assignment=asg,
                        results_per_query=per_q,
                        evidence_counter_start=start,
                    )

                # sequential counter allocation then parallel execution with disjoint id ranges
                # allocate blocks of 50 ids per SA
                sa_coros = []
                for i, asg in enumerate(assignments):
                    start = counter + i * 50
                    sa_coros.append(
                        self._with_retry(
                            paths,
                            stage="sa_research",
                            agent_instance_id=asg["agent_id"],
                            round_id=round_id,
                            coro_factory=lambda a=asg, s=start: _run_sa(a, s),
                        )
                    )
                if sa_coros:
                    await asyncio.gather(*sa_coros)
                self.sa.merge_round_evidence(paths, round_id)
                evidence_after = len(list(paths.evidence.glob("E*.yaml")))
                last_new_evidence = max(0, evidence_after - evidence_before)

                # EA report
                sm.transition("EAReport")
                self._persist(paths, sm, round_id=round_id)
                ea_result = await self._with_retry(
                    paths,
                    stage="ea_report",
                    agent_instance_id="EA-1",
                    round_id=round_id,
                    coro_factory=lambda: self.ea.run_report(
                        paths, round_id=round_id, version=round_id
                    ),
                )
                final_version = round_id
                conclusions = "\n".join(
                    f"- {c}" for c in (ea_result.get("conclusions") or [])
                )
                open_questions = "\n".join(
                    f"- {q}" for q in (ea_result.get("open_questions") or [])
                )

                # AA review
                sm.transition("AAReview")
                self._persist(paths, sm, round_id=round_id)
                review_cfg = self.exec_cfg.get("aa_review") or {}
                r_pers = review_cfg.get("perspectives") or perspectives
                last_review = await self._with_retry(
                    paths,
                    stage="aa_review",
                    agent_instance_id="AA-REVIEW",
                    round_id=round_id,
                    coro_factory=lambda: self.aa.run_review(
                        paths, round_id=round_id, perspectives=r_pers[:n]
                    ),
                )

                # Round decide
                sm.transition("RoundDecide")
                self._persist(paths, sm, round_id=round_id)
                termination = decide_termination(
                    current_round=round_id,
                    max_rounds=self.max_rounds,
                    review=last_review,
                    new_evidence_count=last_new_evidence,
                    next_tasks=last_review.get("next_tasks") or [],
                    historical_tasks=historical_tasks,
                    saturation_cfg=self.saturation_cfg,
                )
                decision = await self.main.decide_round(
                    paths,
                    round_id=round_id,
                    termination=termination,
                    review_summary=str(last_review.get("summary") or ""),
                )
                self._write_round_summary(paths, round_id, plan, last_new_evidence, decision)

                if not decision.get("continue"):
                    logger.workflow.info(
                        "Stopping: %s — %s",
                        decision.get("reason"),
                        decision.get("detail"),
                    )
                    break

                incremental = last_review.get("next_tasks") or []
                # prepare next transition target
                sm.transition("RoundStart")
                self._persist(paths, sm, round_id=round_id)

            # Final summary
            if sm.state != "FinalSummary":
                sm.transition("FinalSummary")
            self._persist(paths, sm, round_id=final_version)
            final_path = self.ea.publish_final(paths, final_version)
            await self.main.final_summary(
                paths,
                goal=goal,
                rounds_executed=final_version,
                final_report_path=final_path,
                open_questions=open_questions,
                conclusions=conclusions,
            )
            sm.transition("Completed")
            self._persist(paths, sm, round_id=final_version, status="completed")
            logger.workflow.info("Session completed: %s", paths.root)
            return paths
        except Exception as exc:  # noqa: BLE001
            logger.errors.exception("Session failed: %s", exc)
            try:
                sm.transition("Failed")
            except Exception:  # noqa: BLE001
                sm.state = "Failed"
            self._persist(paths, sm, round_id=self.workspace.read_state(paths).get("current_round", 0), status="failed")
            raise

    async def resume_session(
        self, session_dir: Path | str, *, force: bool = False
    ) -> SessionPaths:
        paths = self.workspace.load_session(session_dir)
        state = self.workspace.read_state(paths)
        logger = SessionLogger(paths.logs)
        logger.workflow.info("Resuming session from state=%s", state.get("state"))
        current_round = int(state.get("current_round") or 0)
        max_rounds = int(state.get("max_rounds") or self.max_rounds)
        self.max_rounds = max_rounds

        if state.get("status") == "completed" and not force:
            # Detect false-complete: fallback review / empty next tasks while rounds remain
            if self._looks_like_false_complete(paths, current_round=current_round, max_rounds=max_rounds):
                logger.workflow.warning(
                    "Session marked completed but looks falsely finished; "
                    "reopening as failed for resume"
                )
                self._persist(
                    paths,
                    StateMachine("RoundDecide"),
                    round_id=current_round,
                    status="failed",
                )
                state = self.workspace.read_state(paths)
            else:
                logger.workflow.info("Session already completed")
                return paths
        elif state.get("status") == "completed" and force:
            logger.workflow.warning("Force-resuming a completed session")
            self._persist(
                paths,
                StateMachine("RoundStart"),
                round_id=max(current_round, 1),
                status="running",
            )
            state = self.workspace.read_state(paths)

        # Resume strategy: re-enter from failed/incomplete tasks in registry
        registry = self.workspace.read_registry(paths)
        failed = [
            t
            for t in registry.get("tasks", [])
            if t.get("status") in {"failed", "running"}
        ]
        goal = (self.workspace.read_yaml(paths.session / "session_config.yaml")).get(
            "goal"
        ) or (paths.session / "original_request.md").read_text(encoding="utf-8")

        if not failed:
            # Best-effort: if brief exists, continue rounds from current_round
            current_round = int(state.get("current_round") or 0)
            if (paths.session / "research_brief.md").exists() and current_round > 0:
                start = current_round
                # If last round already decided to stop via false fallback, advance
                decision = paths.round_dir(current_round) / "round_decision.yaml"
                if decision.exists():
                    d = yaml.safe_load(decision.read_text(encoding="utf-8")) or {}
                    detail = str(d.get("detail") or "") + str(d.get("review_summary") or "")
                    if (
                        d.get("continue") is False
                        and "Fallback review" in detail
                        and current_round < self.max_rounds
                    ):
                        start = current_round + 1
                return await self._continue_from_round(paths, goal=str(goal), start_round=start)
            return await self.run_session(str(goal))

        # Retry failed tasks only (limited): then continue
        for task in failed:
            logger.workflow.info("Retrying task %s", task)
            stage = task.get("stage")
            round_id = int(task.get("round_id") or 1)
            agent_id = task.get("agent_instance_id")
            try:
                await self._retry_stage_task(paths, stage=stage, round_id=round_id, agent_id=agent_id)
                task["status"] = "ok"
                task["updated_at"] = datetime.now().isoformat()
                self.workspace.upsert_task(paths, task)
            except Exception as exc:  # noqa: BLE001
                logger.errors.error("Retry failed for %s: %s", agent_id, exc)
                raise

        return await self._continue_from_round(
            paths,
            goal=str(goal),
            start_round=int(state.get("current_round") or 1),
        )

    async def _continue_from_round(
        self, paths: SessionPaths, *, goal: str, start_round: int
    ) -> SessionPaths:
        """Simplified continue: run remaining rounds from start_round."""
        logger = SessionLogger(paths.logs)
        sm = StateMachine(self.workspace.read_state(paths).get("state") or "RoundStart")
        # Normalize to RoundStart
        if sm.state not in {
            "RoundStart",
            "AAPlanning",
            "SAResearch",
            "EAReport",
            "AAReview",
            "RoundDecide",
        }:
            sm.state = "RoundStart"
        incremental = None
        # Prefer previous round's next tasks when starting a fresh round
        for probe in (start_round - 1, start_round):
            if probe < 1:
                continue
            nxt = paths.role_outputs(probe, "aa") / "next_round_tasks.yaml"
            if nxt.exists():
                tasks = (yaml.safe_load(nxt.read_text(encoding="utf-8")) or {}).get("tasks")
                if tasks:
                    incremental = tasks
                    break

        historical_tasks: list[dict[str, Any]] = []
        conclusions = ""
        open_questions = ""
        final_version = start_round

        try:
            for round_id in range(max(1, start_round), self.max_rounds + 1):
                if sm.state != "RoundStart":
                    try:
                        sm.transition("RoundStart")
                    except ValueError:
                        sm.state = "RoundStart"
                sm.transition("AAPlanning")
                self.workspace.prepare_round(paths, round_id)
                self._persist(paths, sm, round_id=round_id)

                plan_cfg = self.exec_cfg.get("aa_planning") or {}
                perspectives = (
                    plan_cfg.get("perspectives")
                    or [
                        "technical_completeness",
                        "critical_analysis",
                        "forward_looking",
                    ]
                )[: int(plan_cfg.get("instances") or 3)]

                # Skip completed stages if outputs exist
                search_tasks_path = paths.role_outputs(round_id, "aa") / "search_tasks.yaml"
                if search_tasks_path.exists():
                    tasks = (
                        yaml.safe_load(search_tasks_path.read_text(encoding="utf-8")) or {}
                    ).get("tasks") or []
                else:
                    plan = await self.aa.run_planning(
                        paths,
                        round_id=round_id,
                        perspectives=perspectives,
                        incremental_tasks=incremental,
                    )
                    tasks = plan.get("tasks") or []
                historical_tasks.extend(tasks)

                sm.transition("SAResearch")
                self._persist(paths, sm, round_id=round_id)
                before = len(list(paths.evidence.glob("E*.yaml")))
                if not (paths.role_outputs(round_id, "sa") / "evidence_index.yaml").exists():
                    assignments = self.main.choose_sa_teams(tasks)
                    counter = before + 1
                    await asyncio.gather(
                        *[
                            self.sa.run_assignment(
                                paths,
                                round_id=round_id,
                                assignment=asg,
                                evidence_counter_start=counter + i * 50,
                            )
                            for i, asg in enumerate(assignments)
                        ]
                    )
                    self.sa.merge_round_evidence(paths, round_id)
                new_ev = max(0, len(list(paths.evidence.glob("E*.yaml"))) - before)

                sm.transition("EAReport")
                self._persist(paths, sm, round_id=round_id)
                report_index = paths.role_outputs(round_id, "ea") / "report" / "index.md"
                overview = (
                    paths.role_outputs(round_id, "ea")
                    / "report"
                    / "01_overview"
                    / "overview.md"
                )
                needs_ea = (not report_index.exists()) or (
                    overview.exists()
                    and "Auto-generated overview from evidence."
                    in overview.read_text(encoding="utf-8")
                )
                if needs_ea:
                    ea_result = await self.ea.run_report(
                        paths, round_id=round_id, version=round_id
                    )
                else:
                    ea_result = {"conclusions": [], "open_questions": []}
                final_version = round_id
                conclusions = "\n".join(
                    f"- {c}" for c in (ea_result.get("conclusions") or [])
                )
                open_questions = "\n".join(
                    f"- {q}" for q in (ea_result.get("open_questions") or [])
                )

                sm.transition("AAReview")
                self._persist(paths, sm, round_id=round_id)
                review = await self.aa.run_review(
                    paths, round_id=round_id, perspectives=perspectives
                )
                sm.transition("RoundDecide")
                termination = decide_termination(
                    current_round=round_id,
                    max_rounds=self.max_rounds,
                    review=review,
                    new_evidence_count=new_ev,
                    next_tasks=review.get("next_tasks") or [],
                    historical_tasks=historical_tasks,
                    saturation_cfg=self.saturation_cfg,
                )
                decision = await self.main.decide_round(
                    paths,
                    round_id=round_id,
                    termination=termination,
                    review_summary=str(review.get("summary") or ""),
                )
                self._write_round_summary(
                    paths, round_id, {"tasks": tasks}, new_ev, decision
                )
                if not decision.get("continue"):
                    break
                incremental = review.get("next_tasks") or []
                sm.transition("RoundStart")

            sm.state = "FinalSummary"
            final_path = self.ea.publish_final(paths, final_version)
            await self.main.final_summary(
                paths,
                goal=goal,
                rounds_executed=final_version,
                final_report_path=final_path,
                open_questions=open_questions,
                conclusions=conclusions,
            )
            sm.state = "Completed"
            self._persist(paths, sm, round_id=final_version, status="completed")
            logger.workflow.info("Resume completed: %s", paths.root)
            return paths
        except Exception as exc:  # noqa: BLE001
            logger.errors.exception("Resume failed: %s", exc)
            try:
                sm.transition("Failed")
            except Exception:  # noqa: BLE001
                sm.state = "Failed"
            self._persist(
                paths,
                sm,
                round_id=self.workspace.read_state(paths).get("current_round", 0),
                status="failed",
            )
            raise

    @staticmethod
    def _looks_like_false_complete(
        paths: SessionPaths, *, current_round: int, max_rounds: int
    ) -> bool:
        if current_round >= max_rounds:
            return False
        decision = paths.round_dir(current_round) / "round_decision.yaml"
        if not decision.exists():
            return False
        try:
            d = yaml.safe_load(decision.read_text(encoding="utf-8")) or {}
        except Exception:  # noqa: BLE001
            return False
        blob = " ".join(
            str(d.get(k) or "")
            for k in ("detail", "review_summary", "reason")
        )
        if "Fallback review due to unstructured model output" in blob:
            return True
        overview = (
            paths.final_report() / "report" / "01_overview" / "overview.md"
        )
        if overview.exists():
            text = overview.read_text(encoding="utf-8")
            if "Auto-generated overview from evidence." in text and len(text) < 200:
                return True
        return False

    async def _retry_stage_task(
        self, paths: SessionPaths, *, stage: str, round_id: int, agent_id: str
    ) -> None:
        # Minimal targeted retry hooks
        if stage == "brief":
            goal = self.workspace.read_yaml(paths.session / "session_config.yaml").get("goal", "")
            await self.main.generate_brief(paths, goal)
            return
        if stage == "aa_planning":
            await self.aa.run_planning(
                paths,
                round_id=round_id,
                perspectives=["technical_completeness", "critical_analysis", "forward_looking"],
            )
            return
        if stage == "ea_report":
            await self.ea.run_report(paths, round_id=round_id, version=round_id)
            return
        if stage == "aa_review":
            await self.aa.run_review(
                paths,
                round_id=round_id,
                perspectives=["technical_completeness", "critical_analysis", "forward_looking"],
            )
            return
        if stage == "sa_research":
            tasks_path = paths.role_inputs(round_id, "sa") / "search_tasks.yaml"
            tasks = (yaml.safe_load(tasks_path.read_text(encoding="utf-8")) or {}).get("tasks") or []
            asg = {"agent_id": agent_id, "source_group": "mixed", "tasks": tasks}
            await self.sa.run_assignment(paths, round_id=round_id, assignment=asg)
            self.sa.merge_round_evidence(paths, round_id)
            return

    async def _with_retry(
        self,
        paths: SessionPaths,
        *,
        stage: str,
        agent_instance_id: str,
        round_id: int,
        coro_factory,
    ):
        last_exc: Exception | None = None
        for attempt in range(1, self.retry_max + 1):
            self.workspace.upsert_task(
                paths,
                {
                    "round_id": round_id,
                    "stage": stage,
                    "agent_instance_id": agent_instance_id,
                    "status": "running",
                    "attempt": attempt,
                    "updated_at": datetime.now().isoformat(),
                },
            )
            try:
                result = await coro_factory()
                self.workspace.upsert_task(
                    paths,
                    {
                        "round_id": round_id,
                        "stage": stage,
                        "agent_instance_id": agent_instance_id,
                        "status": "ok",
                        "attempt": attempt,
                        "updated_at": datetime.now().isoformat(),
                    },
                )
                return result
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                self.workspace.upsert_task(
                    paths,
                    {
                        "round_id": round_id,
                        "stage": stage,
                        "agent_instance_id": agent_instance_id,
                        "status": "failed",
                        "attempt": attempt,
                        "error": str(exc),
                        "updated_at": datetime.now().isoformat(),
                    },
                )
                if attempt >= self.retry_max:
                    break
                await asyncio.sleep(2 * attempt)
        assert last_exc is not None
        raise last_exc

    def _persist(
        self,
        paths: SessionPaths,
        sm: StateMachine,
        *,
        round_id: int,
        status: str = "running",
    ) -> None:
        self.workspace.write_state(
            paths,
            {
                "task_id": paths.root.name,
                "state": sm.state,
                "current_round": round_id,
                "max_rounds": self.max_rounds,
                "provider": self.provider_name,
                "status": status,
            },
        )

    @staticmethod
    def _write_round_summary(
        paths: SessionPaths,
        round_id: int,
        plan: dict[str, Any],
        new_evidence: int,
        decision: dict[str, Any],
    ) -> None:
        text = f"""# Round {round_id} Summary

## Search Tasks
{len(plan.get('tasks') or [])}

## New Evidence Cards
{new_evidence}

## Decision
- continue: {decision.get('continue')}
- reason: {decision.get('reason')}
- detail: {decision.get('detail')}
"""
        (paths.round_dir(round_id) / "round_summary.md").write_text(text, encoding="utf-8")
