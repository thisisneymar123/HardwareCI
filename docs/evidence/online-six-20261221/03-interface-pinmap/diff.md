# HardwareCI diff

- comparable: `True`
- event_count: `3`

| Type | Object | Before | After |
|---|---|---|---|
| `NET_ENDPOINTS_CHANGED` | `I2C_SDA` | [["J1@3a51eecf1a5ed2a7", "1"], ["J2@3a51eecf1a5ed2a7", "1"], ["R1@3a51eecf1a5ed2a7", "2"]] | [["J2@3a51eecf1a5ed2a7", "1"], ["R1@3a51eecf1a5ed2a7", "2"]] |
| `NET_ENDPOINTS_CHANGED` | `IRQ` | [["J1@3a51eecf1a5ed2a7", "4"], ["J2@3a51eecf1a5ed2a7", "4"]] | [["J1@3a51eecf1a5ed2a7", "1"], ["J1@3a51eecf1a5ed2a7", "4"], ["J2@3a51eecf1a5ed2a7", "4"]] |
| `PIN_CONNECTION_CHANGED` | `J1@3a51eecf1a5ed2a7.1` | "I2C_SDA" | "IRQ" |
