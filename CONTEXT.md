# Hermes

Hermes is a personal AI agent with CLI, TUI, and messaging gateway
interfaces. It manages conversations, tools, skills, and multi-instance
coordination. This glossary defines canonical domain terms used across
the agent codebase, configuration, and documentation.

## Language

**Thin Boot**:
Config-gated boot mode that reduces the system prompt to ~2K tokens, loading only a minimal intent-router identity, skills index, and SHARED_STATE summary.
_Avoid_: light mode, minimal mode, slim boot

**Full Boot**:
Default boot mode that loads the complete system prompt including SOUL.md, all context files, and memory. No configuration needed — this is the default.
_Avoid_: normal boot, standard mode, heavy boot

**Dispatch**:
Sending a task to Harmony via the Hermes CLI, creating a session with a spec attached.
_Avoid_: call, invoke, trigger

**Pulse**:
SharedStatePulse — lightweight per-turn change detection on SHARED_STATE.md using mtime and file size. Returns a concise note when the file has changed; returns None (zero context overhead) when unchanged.
_Avoid_: poll, sync, refresh

**Coordination**:
Filesystem-based multi-instance concurrency management living under HERMES_HOME/coordination/. Prevents conflicts when multiple Hermes instances (CLI, Gateway, TUI) run concurrently.
_Avoid_: sync layer, lock system, concurrency manager

**Session Registry**:
PID-based tracking of active Hermes instances via JSON files in coordination/sessions/. Stale entries are cleaned by checking process liveness with signal 0.
_Avoid_: instance tracker, process list, active connections

**Claim**:
Atomic file in coordination/claims/ preventing duplicate task dispatches. Uses O_CREAT|O_EXCL for atomicity and checks owner PID liveness to reclaim abandoned claims.
_Avoid_: lock, reservation, mutex

**Pending Queue**:
Timestamped files in coordination/pending/ enabling eventual-consistent shared file updates when multiple instances write concurrently.
_Avoid_: buffer, inbox, write queue

**Watcher**:
Interval-polling engine for external data sources. Background process monitors (e.g., terminal tool with notify_on_complete) that detect completion and trigger new agent turns.
_Avoid_: listener, observer, monitor

**Trust Rule**:
Allow/deny/ask permission entry in the security configuration controlling what tools and operations the agent may perform without user confirmation.
_Avoid_: permission, access control, whitelist entry

**Credential Broker**:
The credential_files module managing file passthrough for remote terminal backends. Ensures credential files, skill directories, and cache directories are mounted or synced into sandboxes.
_Avoid_: secret manager, key store, auth handler

**SOUL**:
System prompt file that defines the agent's identity and behavior. SOUL.md is the full prompt; SOUL-thin.md is the minimal intent-router version used in thin boot mode.
_Avoid_: system prompt file, personality file, identity document

**Dispatcher Proxy**:
Compact Harmony routing stub baked into the thin boot system prompt. Enables Harmony command routing without loading the full context. Controlled by agent.include_dispatcher_proxy config.
_Avoid_: routing shim, command forwarder, proxy stub

**Intent Router**:
Thin boot's primary function: classify user intent on the first message before loading full context. Determines whether to inject full context or handle the request with minimal context.
_Avoid_: classifier, intent detector, message sorter

**Toolset**:
Named bundle of tools exposed to the agent, defined in toolsets.py. Each platform adapter picks a base toolset; tools not in an active toolset are invisible to the agent.
_Avoid_: tool group, tool pack, feature set

**Skin**:
Data-driven CLI visual theme customizing banner colors, spinner faces, tool prefixes, and branding text. Loaded from built-in definitions or user YAML files in ~/.hermes/skins/.
_Avoid_: theme, color scheme, visual profile

**Profile**:
Fully isolated Hermes instance with its own HERMES_HOME directory — separate config, API keys, memory, sessions, skills, and gateway state.
_Avoid_: environment, workspace, account

**Curator**:
Background skill-maintenance system that tracks usage on agent-created skills and auto-archives stale ones. Only touches skills with created_by: "agent" provenance; never deletes, only archives.
_Avoid_: skill manager, garbage collector, cleanup daemon

## Relationships

- **Thin Boot** loads a **SOUL** (SOUL-thin.md) containing the **Intent Router** and optionally the **Dispatcher Proxy**
- **Full Boot** loads the complete **SOUL** (SOUL.md) with all context files
- A **Dispatch** creates a **Claim** to prevent duplicate task sends, then routes through **Coordination**
- The **Session Registry** tracks active instances; **Claims** prevent duplicate dispatches; the **Pending Queue** buffers concurrent writes — all three live under **Coordination**
- A **Pulse** fires each turn to detect SHARED_STATE.md changes without a full refresh
- **Toolsets** determine which tools are visible; **Trust Rules** determine which tools require confirmation
- A **Profile** gets its own **Session Registry**, **Coordination** directory, and **Curator** state
- **Skins** are pure data — they customize appearance without affecting **Toolsets** or agent behavior
- The **Credential Broker** mounts files into remote environments; it does not manage API keys (those live in .env)

## Example dialogue

> **Developer:** "Why is the system prompt so small?"
> **Answer:** "The agent is in **Thin Boot** mode. The **SOUL** loaded is SOUL-thin.md, which only contains the **Intent Router**. Full context will inject on the first user message."
> **Developer:** "Two CLI instances are running — will they conflict?"
> **Answer:** "**Coordination** handles this. Each instance registers in the **Session Registry**. If both try to dispatch the same task, the **Claim** system ensures only one succeeds. Concurrent memory writes go through the **Pending Queue**."
> **Developer:** "How do I change the CLI appearance?"
> **Answer:** "Create a **Skin** YAML in ~/.hermes/skins/ or use a built-in one. Set display.skin in config.yaml. **Skins** are pure data — no code changes needed."

## Flagged ambiguities

- "boot" could mean the OS boot process or Hermes startup — resolved: in Hermes context, boot always means agent initialization, specifically **Thin Boot** or **Full Boot**.
- "session" could mean a Hermes CLI session, a Harmony session, or a database session — context determines which. When precision matters, prefix with the system name (e.g., "Hermes session" vs "Harmony session").
- "coordination" could mean the general concept or the specific filesystem-based system — resolved: capitalized **Coordination** refers to the HERMES_HOME/coordination/ subsystem; lowercase "coordination" is the general concept.
- "watcher" is used for both the terminal background process monitor and the SharedStatePulse mechanism — resolved: **Watcher** is the background process monitor; **Pulse** is the SHARED_STATE.md change detector.
- "credential" appears in two contexts: API keys in .env (managed by config) and file mounts for remote backends (managed by the **Credential Broker**). The term inclusion filter from Harmony's CONTEXT.md applies here — only project-specific meanings warrant glossary entries.
