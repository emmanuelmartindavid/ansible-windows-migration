"""Validate synthetic inventory and generate a deterministic, non-executable plan."""
import argparse
import ipaddress
import json
import re
from pathlib import Path

BRANCH = re.compile(r"S[0-9]{3}")
ALIAS = re.compile(r"[A-Za-z0-9_-]+")
ROLES = {"hypervisor", "target"}
NETWORKS = tuple(ipaddress.ip_network(net) for net in (
    "192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24", "2001:db8::/32",
))
STAGES = (
    ("backup_switch", "hypervisor"),
    ("database_dhcp", "target"),
    ("network_cutover", "hypervisor"),
    ("applications", "target"),
    ("acceptance", "target"),
    ("legacy_retirement", "hypervisor"),
)


def load_inventory(path):
    # JSON is a YAML subset understood by Ansible's inventory plugin.
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    branches = {}
    names, addresses = set(), set()
    for region, region_data in data["all"]["children"].items():
        if not ALIAS.fullmatch(region):
            raise ValueError("Invalid region")
        for code, group in region_data["children"].items():
            if not BRANCH.fullmatch(code) or code in branches:
                raise ValueError(f"Invalid or duplicate branch: {code}")
            hosts = {}
            for alias, host in group["hosts"].items():
                role = host["migration_role"]
                address = ipaddress.ip_address(host["ansible_host"])
                if not ALIAS.fullmatch(alias) or not alias.startswith(code + "_") or alias in names:
                    raise ValueError("Invalid or duplicate host alias")
                if role not in ROLES or role in hosts:
                    raise ValueError("Invalid or duplicate host role")
                if address in addresses or not any(address in network for network in NETWORKS):
                    raise ValueError("Only unique documentation IPs are allowed")
                hosts[role] = {"alias": alias, "address": str(address)}
                names.add(alias)
                addresses.add(address)
            if set(hosts) != ROLES:
                raise ValueError(f"Missing host role: {code}")
            branches[code] = {"region": region, "hosts": hosts}
    if not branches:
        raise ValueError("Empty inventory")
    return branches


def build_plan(branches, code):
    if code not in branches:
        raise ValueError("Select an exact branch from inventory")
    branch = branches[code]
    steps = []
    for number, (name, role) in enumerate(STAGES, 1):
        steps.append({
            "step": number, "stage": name, "host": branch["hosts"][role]["alias"],
            "address": branch["hosts"][role]["address"],
            "requires": [number - 1] if number > 1 else [],
            "manual_approval": name in {"network_cutover", "legacy_retirement"},
        })
    return {"mode": "simulation_only", "branch": code, "region": branch["region"], "steps": steps}


def main():
    parser = argparse.ArgumentParser(description="Offline synthetic migration plan")
    parser.add_argument("--inventory", default="inventory.yml")
    parser.add_argument("--branch", required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(build_plan(load_inventory(args.inventory), args.branch), indent=2))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
