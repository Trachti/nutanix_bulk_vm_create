import http.client
import json
import ssl
import time

NTNX_PRISMCENTRAL_IP = "YOUR_IP:9440"
PC_TOKEN = "YOUR GENERATED TOKEN FROM nutanix_auth.py"


def get_conn(host=NTNX_PRISMCENTRAL_IP):
    context = ssl._create_unverified_context()
    return http.client.HTTPSConnection(host, context=context)


def api_request(method, url, payload=None, host=NTNX_PRISMCENTRAL_IP, token=PC_TOKEN, extra_headers=None):
    conn = get_conn(host)
    headers = {
        "Accept": "application/json",
        "Authorization": token,
        "Content-Type": "application/json",
    }
    if extra_headers:
        headers.update(extra_headers)
    body = None if payload is None else payload if isinstance(payload, str) else json.dumps(payload)
    conn.request(method, url, body=body, headers=headers)
    res = conn.getresponse()
    raw = res.read().decode("utf-8")
    try:
        data = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        data = {"raw": raw}
    if res.status >= 400:
        raise RuntimeError(f"API error {res.status} on {host}{url}: {data}")
    return data, res.status


def task_uuid(response):
    return (response.get("status", {}).get("execution_context", {}).get("task_uuid")
            or response.get("task_uuid")
            or response.get("status", {}).get("task_uuid"))


def wait_for_task(task_id, timeout=300, interval=5):
    start = time.time()
    while time.time() - start < timeout:
        data, _ = api_request("GET", f"/api/nutanix/v3/tasks/{task_id}")
        status = str(data.get("status", "")).upper()
        if status in {"SUCCEEDED", "FAILED", "ABORTED"}:
            return data
        time.sleep(interval)
    raise TimeoutError(f"Task {task_id} reached timeout after {timeout}s.")


def list_vms(page_size=100):
    offset, results = 0, []
    while True:
        payload = {"kind": "vm", "length": page_size, "offset": offset}
        data, _ = api_request("POST", "/api/nutanix/v3/vms/list", payload)
        entities = data.get("entities", [])
        if not entities:
            break
        results.extend(entities)
        total = data.get("metadata", {}).get("total_matches")
        offset += page_size
        if total is not None and offset >= total:
            break
    return results


def get_vm_by_name(name):
    for vm in list_vms():
        if vm.get("spec", {}).get("name") == name:
            return vm
    return None


def get_vm(uuid_):
    data, _ = api_request("GET", f"/api/nutanix/v3/vms/{uuid_}")
    return data


def put_vm(uuid_, vm_data, timeout=300, interval=5):
    response, _ = api_request("PUT", f"/api/nutanix/v3/vms/{uuid_}", vm_data)
    tid = task_uuid(response)
    if tid:
        result = wait_for_task(tid, timeout=timeout, interval=interval)
        if str(result.get("status", "")).upper() != "SUCCEEDED":
            raise RuntimeError(f"Task failed: {result}")
    return get_vm(uuid_)

import argparse
import csv

CLUSTER_UUIDS = {"rz1": "UUID_FROM_CLUSTER_1", "rz2": "UUID_FROM_CLUSTER_2", "rz3": "UUID_FROM_CLUSTER_3"}
SUBNET_UUIDS = {"rz1": {"80": "SUBNET_UUID_1"}, "rz2": {"80": "SUBNET_UUID_2"}, "rz3": {"80": "SUBNET_UUID_3"}}
PROJECT_UUID = None


def parse_categories(text):
    categories = {}
    for pair in [x.strip() for x in str(text or "").split(";") if x.strip()]:
        if "=" not in pair:
            raise ValueError(f"Invalid category format: {pair}. Expected KEY=VALUE.")
        key, value = pair.split("=", 1)
        categories[key.strip()] = value.strip()
    return categories


def build_payload(row):
    rz, vlan = row["rz"].lower().strip(), str(row["vlan"]).strip()
    if rz not in CLUSTER_UUIDS:
        raise ValueError(f"Unknown data center key: {rz}")
    if rz not in SUBNET_UUIDS or vlan not in SUBNET_UUIDS[rz]:
        raise ValueError(f"No subnet mapping for data center={rz}, VLAN={vlan}")
    metadata = {"kind": "vm", "categories": parse_categories(row.get("categories")), "use_categories_mapping": False}
    if PROJECT_UUID:
        metadata["project_reference"] = {"kind": "project", "uuid": PROJECT_UUID}
    return {
        "metadata": metadata,
        "spec": {
            "name": row["name"].strip(),
            "description": row.get("description", ""),
            "cluster_reference": {"kind": "cluster", "uuid": CLUSTER_UUIDS[rz]},
            "resources": {
                "num_sockets": 1,
                "num_vcpus_per_socket": int(row["cpu"]),
                "num_threads_per_core": 1,
                "memory_size_mib": int(row["ram"]) * 1024,
                "power_state": "OFF",
                "disk_list": [{"device_properties": {"disk_address": {"adapter_type": "SCSI", "device_index": 0}, "device_type": "DISK"}, "disk_size_mib": int(row["disk"]) * 1024}],
                "nic_list": [{"nic_type": "NORMAL_NIC", "model": "VIRTIO", "is_connected": True, "subnet_reference": {"kind": "subnet", "uuid": SUBNET_UUIDS[rz][vlan]}}],
            },
        },
    }


def set_power(uuid_, state):
    vm = get_vm(uuid_)
    vm.pop("status", None)
    vm["spec"]["resources"]["power_state"] = state.upper()
    return put_vm(uuid_, vm)


def create_vm(row, dry_run=False, skip_existing=False):
    name = row["name"].strip()
    if get_vm_by_name(name):
        if skip_existing:
            return {"name": name, "success": True, "skipped": True}
        raise RuntimeError(f"VM '{name}' already exists.")
    payload = build_payload(row)
    if dry_run:
        return {"name": name, "success": True, "dry_run": True, "payload": payload}
    response, _ = api_request("POST", "/api/nutanix/v3/vms", payload)
    tid = task_uuid(response)
    if tid:
        result = wait_for_task(tid)
        if str(result.get("status", "")).upper() != "SUCCEEDED":
            raise RuntimeError(f"Create task failed: {result}")
    vm = get_vm_by_name(name)
    uuid_ = vm["metadata"]["uuid"]
    if str(row.get("power", "off")).lower() == "on":
        set_power(uuid_, "ON")
    return {"name": name, "success": True, "uuid": uuid_}


def main():
    parser = argparse.ArgumentParser(description="Create multiple Nutanix VMs from a CSV file through Prism Central.")
    parser.add_argument("--csv", required=True)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--skip-existing", action="store_true")
    parser.add_argument("--continue-on-error", action="store_true")
    parser.add_argument("--json-report")
    args = parser.parse_args()
    with open(args.csv, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    results = []
    for i, row in enumerate(rows, 1):
        try:
            item = create_vm(row, args.dry_run, args.skip_existing)
            item["row"] = i
            results.append(item)
            print(f"OK: {row.get('name')}")
        except Exception as exc:
            item = {"row": i, "name": row.get("name"), "success": False, "error": str(exc)}
            results.append(item)
            print(f"FAILED: {row.get('name')}: {exc}")
            if not args.continue_on_error:
                break
    print(json.dumps(results, indent=2, ensure_ascii=False))
    if args.json_report:
        open(args.json_report, "w", encoding="utf-8").write(json.dumps(results, indent=2, ensure_ascii=False))
    if any(not r.get("success") for r in results):
        raise SystemExit(1)

if __name__ == "__main__":
    main()
