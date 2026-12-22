# HardwareCI diff

- comparable: `True`
- event_count: `3`

| Type | Object | Before | After |
|---|---|---|---|
| `NET_ENDPOINTS_CHANGED` | `3V3` | [["J1@3a51eecf1a5ed2a7", "3"], ["J2@3a51eecf1a5ed2a7", "3"], ["R1@3a51eecf1a5ed2a7", "1"], ["R2@3a51eecf1a5ed2a7", "1"]] | [["J1@3a51eecf1a5ed2a7", "3"], ["J2@3a51eecf1a5ed2a7", "3"], ["R1@3a51eecf1a5ed2a7", "1"]] |
| `NET_ENDPOINTS_CHANGED` | `I2C_SCL` | [["J1@3a51eecf1a5ed2a7", "2"], ["J2@3a51eecf1a5ed2a7", "2"], ["R2@3a51eecf1a5ed2a7", "2"]] | [["J1@3a51eecf1a5ed2a7", "2"], ["J2@3a51eecf1a5ed2a7", "2"]] |
| `COMPONENT_REMOVED` | `R2@3a51eecf1a5ed2a7` | {"device_id": "e8a1017683808286", "device_name": "HC_Resistor", "fixed_part": false, "footprint": "HC_R0603", "key": "3a51eecf1a5ed2a7:gge2", "kind": "resistor", "page_id": "3a51eecf1a5ed2a7", "pins": [{"name": "1", "net_id": "name:3V3", "net_name": "3V3", "number": "1"}, {"name": "2", "net_id": "name:I2C_SCL", "net_name": "I2C_SCL", "number": "2"}], "refdes": "R2", "unique_id": "gge2", "value_policy": "generic-ohm-v1", "value_raw": "4.7k", "value_si": 4700.0, "value_unit": "ohm"} | "" |
