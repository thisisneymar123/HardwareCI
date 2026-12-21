# HardwareCI local development rules

- The attached `HardwareCI_AGENT_GUIDE.md` is the project specification, not a
  claim that every proposed API already exists.
- Never report a mock fixture as a real EDA result. Real EDA evidence must keep
  the client version, command, session lifecycle, and artifact path.
- The default repair mode is dry-run. Never modify the source project; apply
  only to an isolated copy after an explicit approval bound to a plan hash.
- Treat incomplete extraction, missing pages, ambiguous identities, and
  unsupported native checks as `UNKNOWN`, `ERROR`, or `BLOCKED`, not `PASS`.
- Do not upload private projects or create cloud projects without the owner's
  explicit approval.
