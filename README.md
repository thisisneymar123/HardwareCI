# HardwareCI

HardwareCI is a Python-first command-line tool for deterministic checks and
semantic diffs of 嘉立创 EDA 专业版 projects. It is deliberately conservative:
the rule engine can say `PASS`, `FAIL`, `UNKNOWN`, or `ERROR`, but it never lets
an AI model declare a circuit safe.

## 当前交付范围

This first implementation delivers the M0/M1 core:

- `hardwareci doctor` probes the installed `lceda-pro` bridge and records the
  installed version and endpoint status.
- `hardwareci snapshot` opens a real `.eprj3` project through the official CLI,
  loads every schematic page, and extracts a normalized snapshot from the
  JLCEDA netlist.
- `hardwareci check` runs safe YAML rules for component values, pin mappings,
  passive paths, and distinct nets.
- `hardwareci diff` compares component, value, pin, net, and coverage semantics;
  coordinates and formatting noise do not create electrical events.
- `hardwareci repair plan` creates a dry-run, approval-required plan for the
  narrow `set_component_value` operation. It does not edit an EDA project yet.

The real EDA repair transaction, native DRC adapter, AI provider, and three
small original demonstration projects remain explicitly blocked until their
API and test evidence exist. No generated JSON fixture is presented as a real
EDA case.

## Quick start

```powershell
python -m pip install -e ".[dev]"
hardwareci doctor --json
hardwareci snapshot --project C:/path/to/Board.eprj3 --out runs/board.json
hardwareci check --snapshot runs/board.json --rules rules.yaml --out runs/check
hardwareci diff --base runs/good.json --head runs/bad.json --out runs/diff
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
client probe. The currently installed client was observed as `4.1.126` and the
bridge connected successfully. The only read-only integration smoke test used
a public X86-PC sample project; it is not the required low-voltage original
case and is therefore not marked as a completed acceptance case.
