# HardwareCI diff

- comparable: `True`
- event_count: `4`

| Type | Object | Before | After |
|---|---|---|---|
| `NET_ENDPOINTS_CHANGED` | `I2C_SCL` | [["J1@3a51eecf1a5ed2a7", "10"], ["J2@3a51eecf1a5ed2a7", "10"], ["J4@3a51eecf1a5ed2a7", "4"], ["R2@3a51eecf1a5ed2a7", "2"]] | [["J1@3a51eecf1a5ed2a7", "10"], ["J2@3a51eecf1a5ed2a7", "10"], ["J4@3a51eecf1a5ed2a7", "3"], ["R2@3a51eecf1a5ed2a7", "2"]] |
| `NET_ENDPOINTS_CHANGED` | `I2C_SDA` | [["J1@3a51eecf1a5ed2a7", "9"], ["J2@3a51eecf1a5ed2a7", "9"], ["J4@3a51eecf1a5ed2a7", "3"], ["R1@3a51eecf1a5ed2a7", "2"]] | [["J1@3a51eecf1a5ed2a7", "9"], ["J2@3a51eecf1a5ed2a7", "9"], ["J4@3a51eecf1a5ed2a7", "4"], ["R1@3a51eecf1a5ed2a7", "2"]] |
| `PIN_CONNECTION_CHANGED` | `J4@3a51eecf1a5ed2a7.3` | "I2C_SDA" | "I2C_SCL" |
| `PIN_CONNECTION_CHANGED` | `J4@3a51eecf1a5ed2a7.4` | "I2C_SCL" | "I2C_SDA" |
