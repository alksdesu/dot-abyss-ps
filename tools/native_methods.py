from __future__ import annotations

from pathlib import Path

from .binary_reader import BinaryFormatError, BinaryReader, compressed_uint
from .managed_metadata import ManagedMetadata


def named_strings(blob: bytes) -> dict[str, str]:
    reader = BinaryReader(blob, "attribute")
    if len(blob) < 4 or reader.uint(0, 2) != 1:
        return {}
    offset, result = 4, {}
    for _ in range(reader.uint(2, 2)):
        if reader.uint(offset, 1) not in (0x53, 0x54) or reader.uint(offset + 1, 1) != 0x0E:
            break
        offset += 2
        pair = []
        for _ in range(2):
            size, offset = compressed_uint(reader, offset)
            pair.append(reader.take(offset, size).decode("utf-8"))
            offset += size
        result[pair[0]] = pair[1]
    return result


def method_attributes(assembly: ManagedMetadata) -> dict[int, dict[str, str]]:
    result = {}
    for index in range(1, assembly.rows.get(12, 0) + 1):
        parent, _, value = assembly.row(12, index)
        if not parent & 31:
            result.setdefault(parent >> 5, {}).update(named_strings(assembly.blob(value)))
    return result


def method_addresses(attributes: dict[int, dict[str, str]]) -> dict[int, int]:
    return {method: int(values["RVA"], 16) for method, values in attributes.items() if int(values.get("RVA", "0"), 16)}


def find_method(assembly: ManagedMetadata, type_name: str, method_name: str) -> int:
    total = assembly.rows.get(2, 0)
    found = []
    for index in range(1, total + 1):
        row = assembly.row(2, index)
        if assembly.string(row[1]) != type_name:
            continue
        end = assembly.row(2, index + 1)[5] if index < total else assembly.rows.get(6, 0) + 1
        found.extend(method for method in range(row[5], end) if assembly.string(assembly.row(6, method)[3]) == method_name)
    if len(found) != 1:
        raise BinaryFormatError(f"{assembly.reader.label}: expected exactly one {type_name}.{method_name}, found {len(found)}")
    return found[0]


class NativeLibrary:
    def __init__(self, path: Path) -> None:
        self.data = path.read_bytes()
        reader = BinaryReader(self.data, path.name)
        header = reader.uint(0x3C)
        optional = header + 24
        if reader.take(header, 4) != b"PE\0\0" or reader.uint(optional, 2) != 0x20B:
            raise BinaryFormatError(f"{path.name}: expected a 64-bit PE image")
        table = optional + reader.uint(header + 20, 2)
        self.sections = [reader.unpack("<8sIIII", table + index * 40) for index in range(reader.uint(header + 6, 2))]
        directory, size = reader.unpack("<II", optional + 112 + 3 * 8)
        base = self.offset(directory)
        self.functions = [reader.unpack("<III", base + index * 12)[:2] for index in range(size // 12)]

    def offset(self, rva: int) -> int:
        for _, virtual_size, address, raw_size, raw in self.sections:
            if address <= rva < address + max(virtual_size, raw_size):
                return raw + rva - address
        raise BinaryFormatError(f"No section maps RVA {rva:#x}")

    def rva(self, offset: int) -> int:
        for _, _, address, raw_size, raw in self.sections:
            if raw <= offset < raw + raw_size:
                return address + offset - raw
        raise BinaryFormatError(f"No section holds file offset {offset:#x}")

    def chunks(self, start: int, stop: int) -> list[tuple[int, int]]:
        return [entry for entry in self.functions if start <= entry[0] < stop]

    def code(self, begin: int, end: int) -> bytes:
        position = self.offset(begin)
        return self.data[position:position + end - begin]
