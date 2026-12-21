# HardwareCI

HardwareCI is a Python-first command-line tool for deterministic checks and
semantic diffs of 嘉立创 EDA 专业版 projects. It is deliberately conservative:
the rule engine can say `PASS`, `FAIL`, `UNKNOWN`, or `ERROR`, but it never lets
an AI model declare a circuit safe.

## 当前交付范围

当前版本已经完成从真实 EDA 读取到隔离副本修复的最小闭环：

- `hardwareci doctor` probes the installed `lceda-pro` bridge and records the
  installed version and endpoint status.
- `hardwareci snapshot` opens a real `.eprj3` project through the official CLI,
  loads every schematic page, and extracts a normalized snapshot from the
  JLCEDA netlist.
- `hardwareci check` runs safe YAML rules for component values, pin mappings,
  passive paths, and distinct nets.
- `hardwareci diff` compares component, value, pin, net, and coverage semantics;
  coordinates and formatting noise do not create electrical events.
- `hardwareci native-check` records the installed EDA native DRC result and
  separates errors from warnings.
- `hardwareci repair plan` creates an approval-bound dry-run plan for the
  narrow `set_component_value` operation.
- `hardwareci repair apply` clones a new project directory, updates only the
  approved real component, saves and reopens it, then reruns rules and diff.
- `hardwareci agent rules` calls a configured Anthropic-compatible model, saves
  only schema-validated rule candidates, and never edits an EDA project.
- `examples/` contains three real low-voltage `.eprj3` good/bad cases, not just
  pre-generated JSON fixtures.
- `scripts/run_examples.ps1` replays all three cases on a Windows machine with
  the real EDA CLI; public CI intentionally runs only the Python core tests.

## Quick start

```powershell
python -m pip install -e ".[dev]"
hardwareci doctor --json
hardwareci snapshot --project C:/path/to/Board.eprj3 --out runs/board.json
hardwareci check --snapshot runs/board.json --rules rules.yaml --out runs/check
hardwareci diff --base runs/good.json --head runs/bad.json --out runs/diff
hardwareci native-check --project C:/path/to/Board.eprj3 --out runs/native-drc.json

# Apply an approved value-only plan to a new directory. The output parent must
# not already exist, which prevents accidental overwrite of an existing copy.
hardwareci repair apply --project C:/path/to/bad.eprj3 --plan runs/plan.json \
  --rules rules.yaml --output runs/repaired/Board-fixed.eprj3 \
  --approve plan-xxxxxxxxxxxx --report runs/repaired/report.json
```

On Windows the adapter invokes `lceda-pro` through `cmd.exe`, because the
installed client documents that PowerShell does not capture its stdout. Every
CLI envelope and every invoke business result is checked.

## Rule example

```yaml
schema_version: 1
rules:
  - id: R1-VALUE
    type: component_value
    severity: error
    component: R1
    component_kind: resistor
    value: {equals: 4700, unit: ohm}
  - id: SDA-PINMAP
    type: pin_connected_to
    component: U1
    pin: "8"
    net: I2C_SDA
```

## Evidence and limits

The capability matrix in `docs/capabilities.md` records the actual local
client probe and repair evidence. The currently installed client was observed
as `4.1.126` and the bridge connected successfully. The examples are low-
voltage structural tests only; they do not prove manufacturing, EMC, functional
safety, or human-contact safety.
