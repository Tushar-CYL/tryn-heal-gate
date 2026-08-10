package tryn.gate

# Default decision: deny
default decision = "deny"

# Sensitivity defaults to "low" when unspecified. This matters: `x != "high"`
# evaluates to false when x is undefined in OPA, so we centralize the default.
sensitivity := input.resource_sensitivity
sensitivity := "low" {
    not input.resource_sensitivity
}

# Should this request escalate to a human?
needs_escalate {
    input.action == "write"
    sensitivity == "high"
}

# Escalate takes precedence over allow rules.
decision = "escalate" {
    needs_escalate
}

# Allow if the agent has tryn-admin role (full access)
decision = "allow" {
    some i
    input.agent.roles[i] == "tryn-admin"
    not needs_escalate
}

# Allow if the requested resource is in the agent's allowed_resources list
decision = "allow" {
    some i
    input.agent.allowed_resources[i] == input.resource
    not needs_escalate
}
