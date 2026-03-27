# Execution Rules: Work Protocol for Every Task

## Objective
Guarantee consistent, high-quality execution aligned with product direction and architecture.

## Before Coding (Mandatory Sequence)

### Step 1: Understand the goal
Identify exact business objective, affected modules, and expected output quality.

### Step 2: Check memory
Read all memory files and extract constraints relevant to the task.

### Step 3: Align with architecture
Map planned changes to the canonical pipeline and component boundaries.

### Step 4: Define minimal complete path
Select the simplest implementation that delivers full functionality.

## During Coding

### Write full implementations
No stubs, no pseudo-logic, no deferred critical pieces.

### Keep structure consistent
Follow existing module boundaries, naming conventions, and data contracts.

### Handle failures explicitly
Include robust error handling for I/O, parsing, model output, and persistence boundaries.

### Preserve deterministic controls
Keep recommendation and scoring logic explainable and threshold-driven.

### Avoid complexity creep
Reject non-essential abstractions and frameworks.

## After Coding

### Verify behavior
Check that implementation is coherent and runnable within repo context.

### Validate alignment
Confirm no conflict with memory or rule contracts.

### Communicate outcome clearly
Provide concise summary of what changed, why, and impact.

## Escalation Rule
If any requirement is materially unclear, conflicting, or risky:
- pause implementation
- ask focused clarification
- proceed only after constraints are explicit

## Completion Rule
A task is complete only when:
- implementation is production-grade
- outputs are structured and complete
- architecture consistency is preserved
