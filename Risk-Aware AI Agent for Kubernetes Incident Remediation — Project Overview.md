# Risk-Aware AI Agent for Kubernetes Incident Remediation

**Project overview — for all team members**

## 1. The project in one sentence

> We are building a risk-aware AI agent that detects and investigates application failures caused by recent Kubernetes deployments, decides whether the problem can be safely fixed autonomously, performs controlled remediation through MCP (Model Context Protocol), and verifies that the service actually recovered before resolving or escalating the incident.

Everything else below is implementation of that one idea.

## 2. The problem, in plain terms

A company runs an app on Kubernetes. A developer ships a new version. Kubernetes deploys it successfully — but the new version has a bug (a broken DB connection, a memory leak, a bad config). The deployment *technically succeeded*, but the *application is now unhealthy*: error rates spike, latency climbs, users see failures.

Traditionally, an engineer gets paged, manually checks dashboards and logs, forms a hypothesis, decides whether to roll back, and then watches to see if it actually worked. That takes time, and users suffer while it does.

We're asking: **can an AI agent safely do this investigation and routine fix instead — including knowing when *not* to act?**

## 3. What we are and are not building

We are narrowly scoped to **deployment-induced failures**: cases where a recent deployment is plausibly the cause of degraded service (bad code, bad config, resource regressions). We are explicitly **not** trying to build an AI that fixes any Kubernetes problem — that's too broad and unsafe for a project like this.

We are also not claiming any of the following, because they're already solved or already exist elsewhere:

- AI-based incident remediation itself is novel (Dynatrace, Datadog, PagerDuty, Rootly, Robusta/Holmes, CAST AI all already do versions of this).
- MCP-based tool access is novel.
- An AI "fixing Kubernetes automatically" is novel.

**Our actual research question is:**

> Under what conditions should an AI agent be allowed to autonomously remediate a deployment-induced Kubernetes failure, and can this reduce recovery time without increasing unsafe remediation — compared to a human and to a simple rule-based system?

That comparison (manual vs. rule-based vs. AI agent) is the actual deliverable, not just "an AI that can roll back a deployment."

Deliberately **out of scope**, on purpose, to keep this buildable and evaluable: RAG/vector databases, multi-agent frameworks, custom ML/LSTM models, Kafka, unrestricted `kubectl`/shell access for the AI, and unnecessary cloud services.

## 4. How the system works end to end

```
Developer deploys new version
              ↓
        Kubernetes runs it
              ↓
      Application degrades
              ↓
      Prometheus detects anomaly (simple statistical threshold — NOT an LLM)
              ↓
        AI Agent activated
              ↓
       Investigate via MCP tools:
         - metrics (Prometheus)
         - logs (Loki)
         - recent deployments (Kubernetes)
         - pod status
         - similar past incidents (Postgres)
              ↓
          AI reasons: is the deployment the likely cause?
              ↓
       Is autonomous action safe? (confidence, reversibility, blast radius, verifiability)
            /                              \
          YES                               NO
           ↓                                 ↓
     Choose a fix (rollback/restart/scale)   Escalate to human
           ↓
     Remediation via MCP → Kubernetes API
           ↓
     Re-check metrics/logs to VERIFY recovery
           ↓
       ┌────────────┴────────────┐
   Recovered                  Still broken
       ↓                           ↓
   Resolve               Retry once more (max 2 attempts total),
                          then escalate if still unresolved
```

The key design principle: **the agent never assumes its action worked.** It has to prove recovery using real data, the same way a human engineer would check a dashboard after making a change — not just declare victory.

## 5. Technology stack, and what each piece is actually for

| Technology | Role in the project |
| --- | --- |
| **Docker** | Packages our demo application into images (a healthy v1, a deliberately buggy v2) |
| **Kubernetes (minikube, local)** | Runs/manages the app; the environment where deployments, rollbacks, restarts and scaling actually happen |
| **Prometheus** | Collects objective metrics: error rate, latency. This is the evidence the anomaly detector and the AI both read |
| **Loki** | Collects application logs (e.g. "database connection timeout") — secondary evidence alongside metrics |
| **Grafana** | Visualization only, for humans watching the demo. The AI never "looks at" Grafana — it queries Prometheus/Loki directly |
| **Statistical anomaly detector** | A simple threshold-based trigger (e.g. error rate crossing X% for N consecutive samples) that *activates* the AI agent. Deliberately not an LLM — there's no reason to use AI to notice "18% errors is abnormal" |
| **MCP (Model Context Protocol)** | The controlled interface between the AI and everything else. The AI never gets raw `kubectl` or raw API access — it only gets nine specific, scoped, validated tools (five read-only investigation tools, four bounded action tools) |
| **LLM (local via Ollama, `qwen3:8b`)** | The actual reasoning engine: correlates metrics + logs + deployment history, forms a hypothesis, decides whether autonomous action is safe, and verifies the outcome |
| **PostgreSQL** *(planned)* | Stores incident history (service, cause, action, outcome) so future incidents can reference similar past ones — plain structured lookup, deliberately no vector DB/RAG |
| **FastAPI + React** *(planned)* | Backend API and dashboard for visualizing incidents, the AI's reasoning, and outcomes |

## 6. Why MCP, specifically

MCP is **not** the intelligence — it's the **control boundary**. The LLM is the brain; MCP is how it's allowed to touch the real world. Instead of handing the AI a shell, we expose nine specific tools:

**Read-only investigation tools:** `get_service_metrics`, `get_recent_logs`, `get_recent_deployments`, `get_pod_status`, `get_similar_incidents` (stub for now, will query Postgres later)

**Bounded action tools:** `rollback_deployment`, `restart_workload`, `scale_workload`, `pause_rollout`

Every tool validates its target against an explicit service allowlist (currently just `payment-service`) and enforces guardrails (e.g. replica counts must be 1–10). The AI literally cannot act on a service it wasn't given, or do anything outside these nine operations — this is the actual safety mechanism the whole project's "risk-aware" claim rests on, not just a design intention.

## 7. Why not just use fixed rules?

We actually build a **rule-based baseline on purpose** — it's one of the three systems we're comparing. A simple rule like "recent deployment + high error rate → rollback" is a perfectly valid automation and a useful floor to measure against. The interesting question is whether an LLM, which can weigh multiple *conflicting* signals (e.g. a real outage that happens to coincide with a deployment, where a rule would wrongly roll back), does meaningfully better than the simple rule — not whether AI can technically call a rollback function at all.

## 8. How we'll measure success

We'll run controlled failure scenarios (bad deployment causing DB errors, memory issues, API breakage — plus scenarios where the deployment is *innocent* and something else is actually wrong) against all three systems — manual, rule-based, AI agent — and measure:

- **MTTR** (mean time to recovery)
- **Diagnosis accuracy** — did it correctly identify the cause?
- **Remediation accuracy** — did it choose the right action?
- **Safe autonomous resolution rate**
- **Unsafe action rate** — how often it acted when it shouldn't have
- **Unnecessary action rate / escalation correctness** — did it know when to *not* act, or when to call in a human?
- **Verification accuracy** — did it correctly tell whether the fix actually worked?

The scenarios where the deployment is innocent are especially important — they're the test of whether the agent knows how to say "don't roll back" instead of just reacting to any error spike.

## 9. Current build status

Built and verified live, end-to-end, against a real local Kubernetes cluster (not simulated):

- ✅ Demo app with healthy v1 / deliberately buggy v2, deployed via Kubernetes manifests, with a proven break → fix (rollback) cycle
- ✅ Prometheus scraping all pods correctly (including fixing a bug where health-check probes were polluting the real error-rate signal)
- ✅ Loki + Promtail shipping real application error logs, correlated with the break/fix cycle
- ✅ Grafana wired up with both as data sources
- ✅ A standalone rule-based anomaly detector + auto-rollback baseline — proven to work completely unattended: detects an anomaly, checks for a recent deployment, rolls back to the correct prior revision, waits out Prometheus's measurement window, verifies recovery, and correctly escalates instead of acting when there's no recent deployment to blame
- ✅ A full MCP server exposing all nine tools, each independently tested against the live cluster, including proving the safety allowlist actually rejects unauthorized services and the guardrails actually reject invalid inputs
- 🔄 **In progress:** the actual AI agent — an LLM (local, via Ollama, `qwen3:8b`, chosen for free/local operation on consumer hardware) acting as an MCP client, reasoning over real evidence and deciding whether to act or escalate. Early testing shows promising signs (clean schema-conformant output, evidence-based reasoning, appropriate caution when data is incomplete) alongside real local-model reliability issues being actively debugged (e.g. the model occasionally describing an action without actually issuing the tool call to perform it — now being fixed with stricter loop enforcement)

Not yet started: PostgreSQL incident history, the React/FastAPI dashboard, and the formal three-way evaluation.

## 10. How the team can divide the work

- **Kubernetes & infrastructure** — Docker, Kubernetes manifests, demo microservices, deployment scenarios, fault injection
- **AI agent** — LLM integration, investigation workflow, reasoning/decision logic, remediation selection
- **MCP & backend** — MCP server and tool definitions, Kubernetes/Prometheus/Loki integration, PostgreSQL, safety controls
- **Dashboard & evaluation** — React dashboard, incident visualization, the experiment framework, metrics, and the manual/rule/AI comparison

Everyone should understand the whole flow above, since each piece depends on the others being real and working, not mocked.

## 11. Talking points, if anyone (e.g. a guide/professor) asks

**What are you building?** A risk-aware AI agent for autonomous remediation of deployment-induced Kubernetes failures.

**Why AI, not just rules?** Because the agent has to correlate several kinds of evidence — metrics, logs, deployment history, Kubernetes state — to figure out the likely cause and pick a response, rather than reacting to a single fixed threshold. We test this claim directly against a rule-based baseline.

**Why MCP?** It gives the AI a controlled, standardized interface to operational tools, so we can expose only approved investigation and remediation actions instead of unrestricted infrastructure access.

**What happens if the AI is wrong?** It has an explicit autonomy policy: it needs reasonable evidence pointing to a recent deployment, it only has reversible actions available, it must verify its own fix with real data, and it has a hard cap on retries before it's required to escalate to a human.

**What's actually novel here?** Not the idea of AI incident remediation — that exists already. The contribution is a controlled, measurable evaluation of *when an AI agent should be trusted to act without a human*, for one well-defined class of failures, compared honestly against simpler alternatives.
