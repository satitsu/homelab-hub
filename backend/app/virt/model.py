from dataclasses import dataclass, field


@dataclass
class Guest:
    """What a source reports about one host, VM or container. None = unknown this time."""
    key: str
    kind: str                          # host | vm | lxc | oci | docker
    name: str
    parent: str | None = None          # key of the node it runs on
    status: str | None = None          # running | paused | stopped | unknown
    os: str | None = None
    os_name: str | None = None
    image: str | None = None
    vmid: int | None = None
    container_id: str | None = None
    interfaces: list[dict] | None = None   # [{name, mac, ipv4, ipv6}]
    details: dict = field(default_factory=dict)


@dataclass
class Snapshot:
    guests: list[Guest] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
