from __future__ import annotations

from .managed_metadata import ManagedMetadata
from .native_methods import NativeLibrary, find_method, method_addresses, method_attributes
from .pc_client import PcClient, PcClientError


MASTER_NAMESPACE = "Project.Master.NoaMessagePack"
ROOT_MODEL = "MFirstDownload"
FORMATTER = ("MFirstDownloadFormatter", "Deserialize")
SKIP = ("MessagePackReader", "Skip")
# Every key comparison that fails jumps to the skip block; two of those jumps are enough to locate it.
BRANCH_SAMPLES = 2


def export_tables(client: PcClient) -> dict:
    assembly = client.dummy("Project.dll")
    models = {item["full_name"]: item for item in ManagedMetadata(assembly.read_bytes(), assembly.name).types((MASTER_NAMESPACE,))}
    tables = {}
    for field in models[f"{MASTER_NAMESPACE}.{ROOT_MODEL}"]["fields"]:
        if field.get("static"):
            continue
        kind = field["type"]
        element = kind.removesuffix("[]") if kind.endswith("[]") else kind.split("<", 1)[1][:-1] if "<" in kind else None
        if element not in models:
            raise PcClientError(f"Master table {field['name']} has an unexpected row type: {kind}")
        tables[field["name"]] = [{"name": column["name"], "type": column["type"]}
                                 for column in models[element]["fields"] if not column.get("static")]
    return tables


def unknown_table_evidence(client: PcClient) -> dict:
    try:
        import capstone
    except ImportError as error:
        raise PcClientError("Install the analysis extra to prove how the client treats unknown master tables") from error
    project = ManagedMetadata(client.dummy("Project.dll").read_bytes(), "Project.dll")
    serializer = ManagedMetadata(client.dummy("MessagePack.dll").read_bytes(), "MessagePack.dll")
    attributes = method_attributes(project)
    addresses = method_addresses(attributes)
    method = find_method(project, *FORMATTER)
    start = addresses[method]
    skip = method_addresses(method_attributes(serializer))[find_method(serializer, *SKIP)]
    native = NativeLibrary(client.require(client.native_library))
    chunks = native.chunks(start, min(address for address in addresses.values() if address > start))
    engine = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_64)
    engine.detail = True
    instructions = [item for begin, end in chunks for item in engine.disasm(native.code(begin, end), begin)]
    targets, calls = {}, []
    for position, item in enumerate(instructions):
        if not item.operands or item.operands[0].type != capstone.x86.X86_OP_IMM:
            continue
        if capstone.CS_GRP_JUMP in item.groups:
            targets.setdefault(item.operands[0].imm, []).append(item.address)
        elif item.mnemonic == "call" and item.operands[0].imm == skip:
            calls.append(position)
    if len(calls) != 1:
        raise PcClientError(f"{'.'.join(FORMATTER)} calls {'.'.join(SKIP)} {len(calls)} times; the unknown-table branch needs a manual review")
    call = instructions[calls[0]]
    block = max(target for target in targets if target <= call.address)
    return {
        "method": ".".join(FORMATTER), "token": f"0x{int(attributes[method]['Token'], 16):08x}", "rva": hex(start),
        "method_end_rva": hex(chunks[-1][1]),
        "unknown_key_branch_rvas": [hex(address) for address in sorted(targets[block])[:BRANCH_SAMPLES]], "skip_block_rva": hex(block),
        "skip_call": f"{hex(call.address)} -> {'.'.join(SKIP)} {hex(skip)}", "map_next_entry_rva": hex(instructions[calls[0] + 1].address),
    }
