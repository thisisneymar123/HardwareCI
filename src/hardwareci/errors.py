class HardwareCIError(Exception):
    """Expected, user-actionable failure."""


class CliError(HardwareCIError):
    """EDA CLI could not be executed or returned a failed envelope."""


class RuleConfigError(HardwareCIError):
    """Rules are malformed or use an unsupported operation."""
