from __future__ import annotations

from dataclasses import dataclass

from marico.agent.prompts import build_system_prompt
from marico.agent.tools import build_tools
from marico.contracts import (CallTask, Clock, ComplianceGate, FollowUpStore, Inventory, LLMClient,
                              OrderService, ProfileStore, RecommendationService, ReferenceData,
                              Retailer, Scheduler)
from marico.voice.agent_loop import AgentLoop


@dataclass(frozen=True)
class AgentDeps:
    clock: Clock
    reference: ReferenceData
    inventory: Inventory
    orders: OrderService
    reco: RecommendationService
    scheduler: Scheduler
    follow_ups: FollowUpStore
    profiles: ProfileStore
    gate: ComplianceGate


def build_agent(deps: AgentDeps, llm: LLMClient) -> AgentLoop:
    tools = build_tools(clock=deps.clock, reference=deps.reference, inventory=deps.inventory,
                        orders=deps.orders, reco=deps.reco, scheduler=deps.scheduler,
                        follow_ups=deps.follow_ups, profiles=deps.profiles, gate=deps.gate)

    def load(task: CallTask) -> Retailer:
        return deps.reference.get_retailer(task.retailer_id)

    return AgentLoop(llm, tools, build_system_prompt, load,
                     now_text=lambda: deps.clock.now().strftime("%Y-%m-%d %H:%M"))
