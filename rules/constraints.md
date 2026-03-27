# Constraints: Architectural and Technology Boundaries

## Purpose
Prevent avoidable complexity and preserve MVP execution speed.

## Hard Constraints (Do Not Introduce)

### 1) No Kafka in MVP phase
Event-stream infrastructure is prohibited unless justified by measured throughput limits and explicitly approved as a documented decision update.

### 2) No microservices decomposition in MVP phase
Do not split into distributed microservices before product and workload maturity require it.

### 3) No unnecessary framework additions
Avoid introducing frameworks that do not directly improve reliability, decision quality, or delivery speed.

### 4) No speculative scaling architecture
Do not build scale-first topology without demonstrated bottlenecks.

## Positive Constraints (Must Follow)

### Keep system local and simple by default
Prefer straightforward deployment and debugging paths for MVP velocity.

### Ensure everything runs end-to-end
Every change must preserve full pipeline operability: crawl, process, analyze, score, store, serve.

### Preserve deterministic business logic
AI outputs must not bypass deterministic rules where business-critical decisions are made.

### Maintain schema consistency
Data contracts and storage schema must remain aligned and versioned responsibly.

## Complexity Gate
Before introducing any major architectural component, confirm all of the following:
- Current bottleneck is measured and documented
- Simpler alternatives were evaluated
- Operational burden is acceptable
- Change improves business outcomes in near term

If these are not met, do not introduce the component.
