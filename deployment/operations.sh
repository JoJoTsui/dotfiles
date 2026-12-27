# shellcheck shell=bash
# shellcheck disable=SC2034 # The public bootstrap consumes the resolved selectors.

resolve_operation() {
    if "$DEPLOY_AGENTS_ONLY" || "$CLI_RELEASE_UPDATE_SET"; then
        fail 'deployment scope options cannot be combined with agent or release updates'
    fi
    if [ -n "$DEPLOY_STARTER" ]; then
        if "$DEPLOY_APPLY_ONLY" || "$DEPLOY_SYSTEM_CONFIG" ||
            "$DEPLOY_LOGIN_SHELL" || "$DEPLOY_PROXY" || "$CLI_BUNDLES_SET" || "$CLI_AGENTS_SET"; then
            fail '--starter cannot be combined with other deployment modes, agents or bundles'
        fi
        CLI_AGENTS=$DEPLOY_STARTER
        CLI_AGENTS_SET=true
        CLI_BUNDLES=none
        CLI_BUNDLES_SET=true
        DEPLOY_AGENTS_ONLY=true
    fi
}
