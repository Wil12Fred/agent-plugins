.DEFAULT_GOAL := help
UV ?= uv

# Every package is independent: its own pyproject, its own tests. The apps share
# `opscore` through the uv workspace; the plugin does not, because a Claude Code
# plugin is installed by copying its directory and has to carry its own.
APPS    := apps/opscore apps/cloudprobe apps/gpull apps/jiractl apps/slackctl apps/gitlabctl \
           apps/terminals apps/claude-sessions apps/codex-sessions apps/agent-sessions apps/slack-bridge \
           apps/slack-app apps/totalpass apps/transbank-sandbox apps/mercadopago-sandbox apps/mcp-hub \
           apps/model-gateway apps/anthropic-models apps/ollama-models apps/openai-models \
           apps/gateway-chat apps/app-channel apps/mathspeech apps/bookkit apps/review-monitor
# Every package with tests marked `integration`.
INTEGRATION := apps/jiractl apps/gitlabctl apps/terminals apps/claude-sessions apps/codex-sessions \
               apps/agent-sessions apps/slack-bridge \
               apps/totalpass apps/transbank-sandbox apps/mercadopago-sandbox apps/mcp-hub \
               apps/anthropic-models apps/ollama-models apps/openai-models
APPS    += apps/notifiers apps/session-alerts apps/device-watch apps/chat-files apps/sessions-api \
           apps/otp apps/plan-limits apps/codemap apps/warden
INTEGRATION += apps/device-watch
PLUGINS := plugins/agent-toolkit
ALL     := $(APPS) $(PLUGINS)

.PHONY: hooks ui-check ui-e2e ui-android ui-install help sync test lint fmt typecheck validate layers namegate scripts check integration install-claude install-agents clean

help: ## Show the available targets
	@grep -hE '^[a-z-]+:.*?## ' $(MAKEFILE_LIST) | awk -F':.*?## ' '{printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

sync: ## Install every package
	@# One sync of the whole workspace (agent-toolkit is a member). `uv sync` package by package
	@# made the shared .venv exact to each in turn, so it ended holding only the last one.
	$(UV) sync --quiet --all-packages --all-extras
	@# The vendor's SDK, pinned: only archiving and deleting Claude sessions needs it.
	@if command -v npm >/dev/null; then \
	  npm ci --prefix apps/claude-sessions/src/claude_sessions/node --legacy-peer-deps \
	    --omit=optional --ignore-scripts --no-audit --no-fund --silent; \
	else echo "npm not found: Claude sessions cannot be archived or deleted"; fi

test: ## Run every offline suite. Integration is opt-in; see `make integration`
	@# Same as typecheck: `pytest | tail -1` alone would turn a red suite into a green gate.
	@set -e; for p in $(ALL); do printf "%-26s " "$$p"; \
		out=$$(cd $$p && $(UV) run pytest -q) || { echo; echo "$$out"; exit 1; }; \
		echo "$$out" | tail -1; done

integration: ## Run the suites that touch this machine and the network
	@set -e; for p in $(INTEGRATION); do \
	  printf "%-26s " "$$p"; \
	  out=$$(cd $$p && $(UV) run pytest -m integration -q) || { echo; echo "$$out"; exit 1; }; \
	  echo "$$out" | tail -1; done

lint: ## Ruff over every package
	@# Same as typecheck: `ruff | tail -1` alone reports tail's exit code, so a lint error never failed the gate.
	@set -e; for p in $(ALL); do printf "%-26s " "$$p"; \
		out=$$(cd $$p && $(UV) run ruff check --no-cache src tests --output-format=concise) || { echo; echo "$$out"; exit 1; }; \
		echo "$$out" | tail -1; done

fmt: ## Ruff format (writes)
	@set -e; for p in $(ALL); do (cd $$p && $(UV) run ruff format src tests --quiet && $(UV) run ruff check --no-cache src tests --fix --quiet) || true; done

typecheck: ## mypy --strict over every package
	@# `mypy | tail -1` alone reports tail's exit code, so a type error never failed the gate.
	@set -e; for p in $(ALL); do printf "%-26s " "$$p"; \
		out=$$(cd $$p && $(UV) run mypy src) || { echo; echo "$$out"; exit 1; }; \
		echo "$$out" | tail -1; done

validate: ## Every plugin manifest still parses, and every skill routes, links and cites
	@printf "%-26s " "tools/skillcheck"; out=$$(python3 tools/skillcheck.py) || { echo; echo "$$out"; exit 1; }; \
		echo "$$out" | tail -1
	@# Same again for `claude plugin validate | tail -1`. And no `claude` on PATH fails rather than skips.
	@set -e; for p in plugins/*/; do printf "%-26s " "$$p"; \
		out=$$(claude plugin validate "$$p") || { echo; echo "$$out"; exit 1; }; \
		echo "$$out" | tail -1; done

# The name gate is stdlib-only and runs before anything is installed; its own
# lint, types and tests go through `uv run --no-project` so it stays that way.
NAMEGATE_RUFF := --line-length 100 --target-version py311 --select E,F,I,UP,B,SIM
namegate: ## No denylisted name or secret shape in any tracked file
	@printf "%-26s " "tools/namegate lint"; \
		out=$$($(UV) run --quiet --no-project --with ruff \
			ruff check --no-cache $(NAMEGATE_RUFF) --output-format=concise tools) \
			|| { echo; echo "$$out"; exit 1; }; \
		echo "$$out" | tail -1
	@printf "%-26s " "tools/namegate types"; \
		out=$$($(UV) run --quiet --no-project --with mypy --with pytest \
			mypy --strict --python-version 3.11 tools/namegate.py tools/skillcheck.py tools/tests) \
			|| { echo; echo "$$out"; exit 1; }; \
		echo "$$out" | tail -1
	@printf "%-26s " "tools/namegate tests"; \
		out=$$($(UV) run --quiet --no-project --with pytest \
			pytest -q -p no:cacheprovider tools/tests) \
			|| { echo; echo "$$out"; exit 1; }; \
		echo "$$out" | tail -1
	@printf "%-26s " "tools/namegate scan"; python3 tools/namegate.py

# The stack's own tests belong to no package: they read every one, as text.
LAYERS_RUFF := --line-length 100 --target-version py311 --select E,F,I,UP,B,SIM
layers: ## What each package of the stack may import and must never name
	@printf "%-26s " "apps/tests lint"; \
		out=$$($(UV) run --quiet --no-project --with ruff \
			ruff check --no-cache $(LAYERS_RUFF) --output-format=concise apps/tests) \
			|| { echo; echo "$$out"; exit 1; }; \
		echo "$$out" | tail -1
	@printf "%-26s " "apps/tests types"; \
		out=$$($(UV) run --quiet --no-project --with mypy --with pytest \
			mypy --strict --python-version 3.11 apps/tests) \
			|| { echo; echo "$$out"; exit 1; }; \
		echo "$$out" | tail -1
	@printf "%-26s " "apps/tests"; \
		out=$$($(UV) run --quiet --no-project --with pytest \
			pytest -q -p no:cacheprovider apps/tests) \
			|| { echo; echo "$$out"; exit 1; }; \
		echo "$$out" | tail -1

# Skill scripts are standalone stdlib files copied with their skill, so they belong
# to no package; their tests live beside the plugin and run without one. Only the
# scripts listed here are gated; older ones join when they get tests.
SCRIPTS := plugins/workstation/skills/linux-xfce-workstation-ops/scripts/webapp_launch.py \
           plugins/workstation/skills/linux-pipewire-audio-ops/scripts/sink_keepawake.py \
           plugins/workstation/skills/linux-monitor-wake-edid/scripts/edid_last_good.py \
           plugins/slack-bridge/hooks/only_the_bridge_posts.py \
           plugins/agent-sessions/hooks/keep_question.py \
           plugins/ui-review/skills/reviewing-an-interface/scripts/ui_dump_check.py \
           plugins/agent-toolkit/skills/choosing-connectors-and-apps/scripts/session_loads.py
SCRIPT_TESTS := plugins/workstation/tests plugins/slack-bridge/tests plugins/ui-review/tests \
                plugins/agent-sessions/tests
scripts: ## Lint, type-check and test the skill scripts listed in SCRIPTS
	@printf "%-26s " "skill scripts lint"; \
		out=$$($(UV) run --quiet --no-project --with ruff \
			ruff check --no-cache $(LAYERS_RUFF) --output-format=concise $(SCRIPTS) $(SCRIPT_TESTS)) \
			|| { echo; echo "$$out"; exit 1; }; \
		echo "$$out" | tail -1
	@printf "%-26s " "skill scripts types"; \
		out=$$($(UV) run --quiet --no-project --with mypy --with pytest \
			mypy --strict --python-version 3.11 $(SCRIPTS) $(SCRIPT_TESTS)) \
			|| { echo; echo "$$out"; exit 1; }; \
		echo "$$out" | tail -1
	@printf "%-26s " "skill scripts tests"; \
		out=$$($(UV) run --quiet --no-project --with pytest \
			pytest -q -p no:cacheprovider $(SCRIPT_TESTS)) \
			|| { echo; echo "$$out"; exit 1; }; \
		echo "$$out" | tail -1

check: lint typecheck test validate layers namegate scripts ## Every gate; the pre-push hook runs it with ui-check
	@echo "check: all packages clean"

hooks: ## Run the gates before each push, on what is pushed (.githooks/pre-push)
	git config core.hooksPath .githooks

ui-check: ## Type-check and unit-test what is in ui/ (needs `npm ci` in ui/sessions once)
	@test -d ui/sessions/node_modules || { echo "ui-check: run 'npm ci' in ui/sessions first" >&2; exit 1; }
	cd ui/sessions && ./node_modules/.bin/tsc --noEmit && ./node_modules/.bin/jest

ui-e2e: ## The Sessions app's web build in a browser, against scripted programs (opt-in)
	@test -x ui/sessions/node_modules/.bin/playwright || { echo "ui-e2e: run 'npm ci' in ui/sessions first" >&2; exit 1; }
	cd ui/sessions && E2E_REBUILD=1 PYTHON=$(CURDIR)/.venv/bin/python ./node_modules/.bin/playwright test

# One processor, the phones' own: with all four the file is three times as large. An emulator on a PC
# needs ABI=x86_64.
ABI ?= arm64-v8a
ui-android: ## The Sessions app's release APK (needs ANDROID_HOME and JAVA_HOME; ABI=x86_64 for an emulator)
	@test -n "$$ANDROID_HOME" -a -n "$$JAVA_HOME" || { echo "ui-android: set ANDROID_HOME and JAVA_HOME" >&2; exit 1; }
	cd ui/sessions && { test android/.made -nt app.json || { ./node_modules/.bin/expo prebuild --platform android --no-install && touch android/.made; }; }
	@# The bundle again each time: Gradle does not see a change in ui/chat-ui.
	cd ui/sessions/android && ./gradlew :app:createBundleReleaseJsAndAssets --rerun assembleRelease \
		-PreactNativeArchitectures=$(ABI) --console=plain -q; \
		status=$$?; ./gradlew --stop >/dev/null; exit $$status

ui-install: ## Put that APK on a device and check that it is there: make ui-install DEVICE=<serial>
	@test -n "$(DEVICE)" || { echo "ui-install: set DEVICE to a serial of `adb devices`" >&2; exit 1; }
	ui/install.sh "$(DEVICE)" dev.agentplugins.sessions ui/sessions/android/app/build/outputs/apk/release/app-release.apk

install-claude: ## Install the plugins into Claude Code (run from your own terminal)
	@# Not agent-sessions or slack-bridge: they are loaded per worker (claude --plugin-dir);
	@# user-wide, slack-bridge's hook would deny the user's own Slack connector.
	cd "$(HOME)" && claude plugin marketplace add "$(CURDIR)"
	cd "$(HOME)" && claude plugin install agent-toolkit@agent-plugins --scope user
	cd "$(HOME)" && claude plugin install workstation@agent-plugins --scope user
	cd "$(HOME)" && claude plugin install payments@agent-plugins --scope user
	cd "$(HOME)" && claude plugin install booking-partners@agent-plugins --scope user
	cd "$(HOME)" && claude plugin install e-invoicing@agent-plugins --scope user
	cd "$(HOME)" && claude plugin install web-analytics@agent-plugins --scope user
	cd "$(HOME)" && claude plugin install sdlc@agent-plugins --scope user
	cd "$(HOME)" && claude plugin install google-workspace@agent-plugins --scope user
	cd "$(HOME)" && claude plugin install browser-automation@agent-plugins --scope user
	cd "$(HOME)" && claude plugin install ui-review@agent-plugins --scope user
	cd "$(HOME)" && claude plugin install mobile-release@agent-plugins --scope user
	cd "$(HOME)" && claude plugin install jira@agent-plugins --scope user
	cd "$(HOME)" && claude plugin install gitlab@agent-plugins --scope user
	cd "$(HOME)" && claude plugin install cloud-ops@agent-plugins --scope user
	cd "$(HOME)" && claude plugin install datastores@agent-plugins --scope user
	cd "$(HOME)" && claude plugin install cloudflare@agent-plugins --scope user

install-agents: ## Link the skills for Gemini, which has no plugin system (Codex installs the plugins)
	@# Gemini reads ~/.agents/skills. Codex reads it too: prefer `codex plugin add` there.
	mkdir -p $(HOME)/.agents/skills
	@set -e; for s in $(CURDIR)/plugins/*/skills/*/; do \
	  ln -sfn "$$s" "$(HOME)/.agents/skills/$$(basename $$s)"; done
	@ls $(HOME)/.agents/skills | sed 's/^/  /'

clean: ## Remove caches
	find . -name __pycache__ -type d -prune -exec rm -rf {} + 2>/dev/null || true
	find . \( -name .pytest_cache -o -name .ruff_cache -o -name .mypy_cache \) -prune -exec rm -rf {} + 2>/dev/null || true
