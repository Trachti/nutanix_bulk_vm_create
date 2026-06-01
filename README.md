# Nutanix Bulk VM Creator

Create multiple Nutanix VMs from a CSV file through Prism Central.

## Features

- Creates multiple VMs from CSV
- Supports cluster and subnet mapping
- Supports optional categories in `KEY=VALUE;KEY=VALUE` format
- Supports dry-run mode
- Supports skip-existing mode
- Can write a JSON report
- Uses only the Python standard library

## Configuration

Edit `nutanix_bulk_vm_create.py` and configure:

```python
NTNX_PRISMCENTRAL_IP = "YOUR_IP:9440"
PC_TOKEN = "YOUR GENERATED TOKEN FROM nutanix_auth.py"
CLUSTER_UUIDS = {...}
SUBNET_UUIDS = {...}
```

## CSV Example

```csv
name,description,cpu,ram,disk,rz,vlan,power,categories
vm01,Test VM,2,4,80,rz1,80,off,Environment=Test;Owner=Infrastructure
vm02,Production VM,4,8,120,rz2,80,on,Environment=Production
```

## Usage

```bash
python nutanix_bulk_vm_create.py --csv vms.csv --dry-run
python nutanix_bulk_vm_create.py --csv vms.csv --continue-on-error --json-report report.json
```

## Safety Notes

Run `--dry-run` first. Do not commit real tokens, UUIDs, IP addresses, CSV files, or infrastructure details.

## Disclaimer

Example script. Test in a safe environment before production use.
