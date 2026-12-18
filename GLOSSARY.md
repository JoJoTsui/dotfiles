# Dotfiles deployment

This context describes how one set of personal tools and settings is deployed
across devices with different platforms and purposes.

## Language

**Platform**:
The operating environment of a device: Linux, macOS, WSL, or native Windows.
_Avoid_: Host class, profile

**Host role**:
The primary purpose of a device, such as a workstation or a remote compute host.
_Avoid_: Platform, host class

**Deployment profile**:
A combination of platform and host role that selects the tools and settings for
a device.
_Avoid_: Host class

**Profile preset**:
A named choice of platform and host role for a common deployment.

**Public adapter**:
One of the public deployment entry points that produces a deployment plan:
the Bash adapter for Linux, macOS, and WSL, or the PowerShell adapter for
native Windows. A platform's plan is read from the adapter that owns it.
_Avoid_: Platform adapter, Plan renderer

**Stage contract**:
The shared table that names every deployment stage, its common order, the
platform that owns it, the run facts it requires, and its network class.
Both public adapters resolve their ordered stages from it, each adapter keeps
the handler of the stages it runs, and the two sets must cover each other.
The network class is the Unix adapter's routing decision; native Windows does
not run the temporary deployment proxy.
_Avoid_: Step list, Proxy policy

**Manager pin**:
The version and per-target release digests of one bootstrap manager, treated as
a single value. A version without matching digests is not a pin.
_Avoid_: Version, version pin

**Shared shell history**:
One logical collection of commands entered across devices in Nushell, Bash, and
Zsh. Coding-agent conversations and sessions are outside this term.
_Avoid_: Shared history, agent history

**Shared shell settings**:
The environment values and interactive behavior intended to agree across the
shells available in a deployment profile.

**Managed launcher directory**:
The directory the deployment owns the managed launchers in, `~/.local/bin`. It
resolves before the Bun directory in the managed PATH on macOS, so a launcher
for an adopted agent wins.
_Avoid_: Agent directory, Local bin

**Common defaults**:
The portable tools and settings selected by default for every supported device.

**Full default deployment**:
The complete baseline environment selected by a deployment profile, including
common tools, coding agents, shared shell settings, instructions, and skills.
Optional tool bundles and account or system changes are separate selections.
_Avoid_: All optional tools, system setup

**Tool bundle**:
A selectable group of specialist tools added to the common defaults, such as
bioinformatics, GPU, or desktop tools.

**Installer**:
A mechanism that provides a command to a deployment: Homebrew, a Pixi
environment, or a native release.
_Avoid_: Manager, package manager

**Installer order**:
The per-platform sequence that decides which installer provides a command the
device does not have.
_Avoid_: Install priority, tool priority

**Adopted command**:
A command the device already provides and ordinary deployment uses as it is.
_Avoid_: Provisioned command

**Provisioned command**:
A command the deployment installed through an installer.
_Avoid_: Adopted command

**Version floor**:
The lowest version of an installer-owned command that a deployment accepts. The
installer still owns the installed version, and the observed version is
recorded separately.
_Avoid_: Minimum pin, exact pin

**Accepted installation**:
A managed installation that passed the provider and capability checks for its
target. An ordinary repair preserves its accepted identity.

**Installation record**:
Device-owned evidence of which provider, artifact, and checks produced an
accepted installation on this device.

**Explicit update**:
An operator-selected operation that may advance the accepted installation for
a named scope.

**Explicit recovery**:
An operator-selected operation that makes required dependencies ready and
restores eligible saved sessions through their native owner.

**Installation provider**:
An installer that supplies one coding agent's command on a platform. Older
text calls it an agent provider; the two mean the same thing.
_Avoid_: Provider, model provider, agent manager, package

**Agent provider chain**:
The ordered agent providers a platform tries for one agent, such as Homebrew
then Bun on macOS.
_Avoid_: Installer order, agent order

**Agent provider catalog**:
The repository-owned list of agent provider records. Each record names one
agent, one provider, the package or release, the version, the commands, the
platforms, the chain order, and the Herdr kind.
_Avoid_: Agent catalog, client list

**Shared agent instructions**:
The personal operating rules that apply to coding agents across projects and
devices. A project's own instructions describe that project's separate contract.

**Global agent integration**:
Skills and guidance available to a coding agent across projects on one device.
It does not imply that a particular project has been initialized.

**Herdr integration**:
The agent-side hook, plugin, or extension Herdr writes so it can identify,
report, and resume a coding agent's session. It is distinct from global agent
integration, and its bytes are owned by Herdr rather than by this repository.
_Avoid_: Global agent integration, plugin

**Client hook**:
A lifecycle command MiniMax Code runs from its user or project hook file, such
as the Herdr reporter or the permission recorder. It is distinct from a Herdr
integration, which Herdr writes.
_Avoid_: Hook script, plugin hook

**Permission prompt**:
One `PermissionRequest` event for a single tool call, when the client needs a
decision before the tool runs.
_Avoid_: Approval request, permission dialog

**Permission outcome**:
What happened to a permission prompt's tool call: approved, denied, failed, or
unresolved.
_Avoid_: Decision, verdict

**Permission history**:
The device-owned, append-only record of permission prompts and their outcomes.
_Avoid_: Permission log, approval history

**Permission recorder**:
The managed client hook that writes the permission history.
_Avoid_: Permission logger

**Permission rule**:
An entry of the client's own permission store that allows, denies, or asks for
a tool input through a matcher.
_Avoid_: Approval rule, allowlist entry

**Skill catalog**:
The repository-owned list of skills, their upstream sources, and their pinned
bytes.
_Avoid_: Skill library, installed skills

**Skill lock**:
The pinned commit or archive digest that a skill catalog row resolves to.
_Avoid_: Skill version

**Skill profile**:
The set of catalog skills one client receives. The shared tree is the profile
root of Pi and OpenCode, whose merged settings register it.
_Avoid_: Skill list, skill set

**Skill review gate**:
The check that measures a skill library against the description and
root-document budgets and applies the ratchet. It reports the per-client
inventory, the findings, and the ratchet result.
_Avoid_: Skill budget, Lint

**Skill review exception**:
A catalog row that is above a budget and is kept as a reviewed exception with
its measured values and a reason. A new row above a budget, and a row whose
measurements no longer match its exception, fail the skill review gate.
_Avoid_: Skill waiver, Exemption

**Managed skill**:
A skill directory the deployment wrote into a discovery root and may prune when
it leaves the profile.
_Avoid_: Installed skill

**Managed skill inventory**:
The device-state record of the managed skill directories per discovery root.
It says which directories the deployment owns, so a skill that leaves the
profile can be pruned and a device skill never can.
_Avoid_: Skill lock, Skill list

**Device skill**:
A skill present in a discovery root that the catalog does not own.
_Avoid_: Extra skill, unmanaged skill

**Skill collision**:
An entry in a managed root that carries the name of a selected skill while the
deployment does not own it. The deployment preserves it, reports it, and never
writes through it.
_Avoid_: Overwrite, skill conflict

**Generated skill**:
A skill whose bytes come from a tool installed on the device, such as Herdr's
own instructions. Deployment refreshes its copies from the tool and tracks
them separately from the pinned catalog.
_Avoid_: Vendored skill

**Project initialization**:
The deliberate creation of a tool's working state for a selected project.
It is separate from making the tool available to coding agents.

**Disabled integration**:
An integration unavailable to agent discovery and automatic invocation, with
its previous configuration and resources retained so it can be restored.

**Simulated home**:
A disposable home used to validate a deployment without changing the current
device's home or settings.

**Native validation**:
Verification of a deployment on its target operating system and processor
architecture without processor emulation.

**Native report**:
The record a native validation leaves: the checkout it verified and the
outcome of every scenario it attempted. A scenario that did not run states
its reason, and a runner that cannot execute natively is unavailable rather
than passed.

**Scenario outcome**:
The result one verification scenario reached: passed, failed, skipped, or
unavailable. A scenario that started and never passed failed inside it; a
scenario that was never started was never reached, which is not a failure of
that scenario.
_Avoid_: Test marker, Suite result

**Checkout identity**:
The revision a verification run established before it started testing, with
the tree it names and a digest of the source bytes. A checkout names its own
revision; a transported source names the revision its transport supplied. An
unknown or mismatched revision establishes no acceptance.
_Avoid_: Report identity, Source stamp

**Container validation**:
Verification of a deployment within a disposable container. The container's
operating environment and execution limits are part of the result.

**Emulated validation**:
Verification of a deployment while its target processor architecture is
translated. The result establishes behavior under that translation.

**T9K profile**:
The Linux remote-compute deployment used for T9K. It is distinct from the legacy
T9K installation and that device's existing state.

**Deployment match**:
Agreement between a device item and the selected deployment's declared version,
content, or behavior. Exact agreement is distinct from a compatible difference.

**Intentional legacy adaptation**:
A device-specific difference retained deliberately for an existing installation.
It is documented separately from accidental deployment drift.

**Migration rehearsal**:
Verification of a deployment starting from an existing device's configuration
and preservation constraints.
_Avoid_: Fresh installation, live application

**Deployment step**:
One named stage of a bootstrap run, such as installing managers or applying the
source. A step that fails ends the run; a step that has nothing to do succeeds.

**Account shell**:
The program recorded in the account database for a login session. It is not
necessarily the interactive shell a TTY ends up running.
_Avoid_: Login shell

**Interactive login shell**:
The shell a TTY login actually runs after the account shell's startup guard; it
may replace itself with another shell.
_Avoid_: Login shell, pane shell

**Pane shell**:
The default command a terminal multiplexer starts in a new pane.
_Avoid_: Login shell

**Agent tool shell**:
The client-owned shell an agent uses for tool commands, independent of the pane
shell.
_Avoid_: Pane shell, login shell

**Script shell**:
The managed shell a launcher keeps for script arguments and agent entry points:
Bash on Linux and WSL, Zsh on macOS.
_Avoid_: Agent tool shell, Pane shell, Login shell

**Model provider**:
A vendor account or API key whose models the model gateway serves under
`provider/model`. A subscription read from an agent's own sign-in is one.
_Avoid_: Provider, agent provider, installation provider

**Model gateway**:
The local process that serves OpenAI, Anthropic and Gemini compatible requests
on `127.0.0.1:3425` and routes each one to a model provider. Magpie is the
gateway on this deployment.
_Avoid_: Proxy, relay, router

**Routing group**:
Several models an agent picks as one under `group/<id>`, with an ordered
membership and one routing mode.
_Avoid_: Model pool, fallback list

**Drain**:
The routing mode that spends one member's accounts or keys until they are used
up, moves to the next member, and never returns to an earlier one in that
period. It is Magpie's "Until used up".
_Avoid_: Failover, order

**Agent wiring**:
Pointing a coding agent's configuration at the model gateway and one routing
group. It is distinct from installing the agent.
_Avoid_: Agent setup, agent install

**MiniMax Code advisor**:
The second model that reviews a MiniMax Code session, running proactively on
the fixed `group/advisor` route. The deployment owns only its four scalars
(`advisor.enabled`, `advisor.mode`, `defaultAdvisor.enabled`,
`defaultAdvisor.model`); Magpie owns the generated provider entry, and every
other key belongs to the device.
_Avoid_: Reviewer model, subagent

**Executor route**:
The routing group a client's own main sessions run on, and the group its
`supervision.tsv` row must name while that pair is enabled: `group/workhorse`
for native advisor and reviewer-child pairs, or `group/advisor` for
orchestrator pairs whose main session delegates to workhorse children.
_Avoid_: Main model, default model

**Supervisor route**:
The second routing group in a client's supervision pair: the reviewing model's
route for native advisors and reviewer children, or the worker child route for
an orchestrator. The [supervision catalog](deployment/magpie/supervision.tsv)
lists the live and parked client pairs.
_Avoid_: Advisor model, reviewer (as a route)

**Orchestrator pair**:
A supervision pair whose main session runs on `group/advisor` and delegates
bounded work to `workhorse` children on `group/workhorse`. OpenCode and the
Codex Magpie profile use it.
_Avoid_: Supervisor subagent

**Checkpoint supervision**:
Supervision that costs the strong account only when the executor asks: at a
named boundary, on a failed gate, or on a plan before it is committed to. The
alternative a native advisor implements is a cadence — every tenth step — which
spends the account whether or not anything needed review.
_Avoid_: Continuous review, per-step review

**Flat model key**:
The spelling Magpie uses for a model id inside its own `models` mapping: every
slash becomes a tilde, so `group/advisor` is `group~advisor`. The client names
the same model as `custom_provider:magpie/group~advisor`.
_Avoid_: Model key, alias

**Model catalog**:
The repository-owned list of model providers, model ids and routing groups the
deployment applies to the gateway. It never carries a credential.
_Avoid_: Provider catalog, agent catalog

**Provider-preserving resume**:
Resuming a thread so that it keeps the provider, the model, and the reasoning
effort it saved. A layer that carries provider definitions only preserves it;
a layer that selects a provider, a model, or an effort replaces it.
_Avoid_: Provider switch, retagging, migration

**Proxy launcher**:
A command that runs a child process with the proxy environment the shared
endpoint decision produced. `with-proxy` and `direct` are the launchers; the
session helpers `noproxy` and `unproxy` change the current session instead.
_Avoid_: Proxy helper, proxy wrapper
