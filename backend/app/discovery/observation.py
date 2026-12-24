from dataclasses import dataclass, field


@dataclass
class Observation:
    """What one source learned about one MAC address."""
    mac: str
    source: str
    ipv4: list[str] = field(default_factory=list)
    ipv6: list[str] = field(default_factory=list)
    hostname: str | None = None
    device_type: str | None = None
    vendor: str | None = None
    role: str | None = None            # router | switch | ap
    parent_mac: str | None = None      # device it is plugged into, if the source knows
    parent_port: str | None = None
    wifi: bool = False                 # connected by Wi-Fi: parent_mac is its access point
    wifi_signal: int | None = None     # dBm
    online: bool = False               # the source saw it on the wire right now
    name: str | None = None            # display name from the source (e.g. a UniFi device name)


@dataclass
class SourceResult:
    name: str
    ok: bool = True
    skipped: bool = False
    error: str | None = None
    observations: list[Observation] = field(default_factory=list)

    def summary(self) -> dict:
        return {"ok": self.ok, "skipped": self.skipped, "error": self.error, "count": len(self.observations)}
