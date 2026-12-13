import importlib.util
from pathlib import Path
import struct


SPEC = importlib.util.spec_from_file_location('abi_extract_stock', Path(__file__).with_name('extract_stock.py'))
EXTRACT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(EXTRACT)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def elf_hash(value):
    result = 0
    for byte in value.encode('ascii'):
        result = (result << 4) + byte
        high = result & 0xf0000000
        if high:
            result ^= high >> 24
        result &= ~high
    return result & 0xffffffff


def parse(data):
    meta = EXTRACT.elf32(data)
    require(meta['flags'] >> 24 == 5, 'not_arm_eabi5')
    shoff = struct.unpack_from('<I', data, 32)[0]
    entsize, count = struct.unpack_from('<HH', data, 46)
    sections = [struct.unpack_from('<IIIIIIIIII', data, shoff + i * entsize) for i in range(count)]

    def content(section):
        offset, size = section[4], section[5]
        require(0 <= offset <= len(data) and size <= len(data) - offset, 'section_outside_file')
        return data[offset:offset + size]

    def text(strings, offset):
        require(0 <= offset < len(strings), 'string_offset_outside_table')
        end = strings.find(b'\0', offset)
        require(end >= 0 and end - offset <= 4096, 'invalid_string_termination')
        value = strings[offset:end].decode('ascii')
        require(all(32 <= ord(char) <= 126 for char in value), 'non_printable_symbol_string')
        return value

    dynsyms = [(i, s) for i, s in enumerate(sections) if s[1] == 11]
    require(len(dynsyms) <= 1, 'multiple_dynamic_symbol_tables')
    if not dynsyms:
        return dict(meta, imports=[], exports=[], dynamic_symbols_present=False)
    index, table = dynsyms[0]
    require(table[9] == 16 and table[5] % 16 == 0 and table[6] < count, 'invalid_dynsym')
    require(sections[table[6]][1] == 3, 'dynsym_not_linked_to_string_table')
    strings = content(sections[table[6]])
    symbols = content(table)
    symbol_count = len(symbols) // 16
    version_tables = [s for s in sections if s[1] == 0x6fffffff]
    require(len(version_tables) <= 1, 'multiple_versym_tables')
    versions = None
    if version_tables:
        version_section = version_tables[0]
        require(version_section[6] == index and version_section[5] == symbol_count * 2 and
                version_section[9] in (0, 2), 'versym_size_or_link_mismatch')
        versions = struct.unpack('<' + 'H' * symbol_count, content(version_section))
    definitions, needs = {}, {}

    def entries(section):
        raw = content(section)
        require(section[7] <= 4096 and section[6] == table[6], 'invalid_version_section_link_or_count')
        require(section[7] > 0 or len(raw) == 0, 'version_count_missing')
        return raw

    def unpack(fmt, raw, offset):
        size = struct.calcsize(fmt)
        require(0 <= offset <= len(raw) and size <= len(raw) - offset, 'version_record_outside_section')
        return struct.unpack_from(fmt, raw, offset)

    for section in sections:
        if section[1] == 0x6ffffffd:
            raw, position, visited = entries(section), 0, set()
            for record in range(section[7]):
                require(position not in visited, 'cyclic_verdef')
                visited.add(position)
                version, flags, number, naux, hash_value, aux, next_record = unpack('<HHHHIII', raw, position)
                require(version == 1 and 1 <= naux <= 4096 and aux >= 20, 'invalid_verdef_header')
                names, aux_position, aux_seen = [], position + aux, set()
                for item in range(naux):
                    require(aux_position not in aux_seen, 'cyclic_verdaux')
                    aux_seen.add(aux_position)
                    name_offset, next_aux = unpack('<II', raw, aux_position)
                    names.append(text(strings, name_offset))
                    require((next_aux == 0) == (item == naux - 1), 'invalid_verdaux_chain_length')
                    aux_position += next_aux
                require(number not in definitions and 1 <= number < 0x8000, 'duplicate_or_invalid_verdef_index')
                require(hash_value == elf_hash(names[0]), 'verdef_hash_name_mismatch')
                definitions[number] = {'name': names[0], 'flags': flags, 'parents': names[1:]}
                require((next_record == 0) == (record == section[7] - 1), 'invalid_verdef_chain_length')
                position += next_record
        elif section[1] == 0x6ffffffe:
            raw, position, visited = entries(section), 0, set()
            for record in range(section[7]):
                require(position not in visited, 'cyclic_verneed')
                visited.add(position)
                version, naux, file_offset, aux, next_record = unpack('<HHIII', raw, position)
                require(version == 1 and 1 <= naux <= 4096 and aux >= 16, 'invalid_verneed_header')
                provider = text(strings, file_offset)
                require(provider in meta['needed'], 'verneed_provider_not_in_needed')
                aux_position, aux_seen = position + aux, set()
                for item in range(naux):
                    require(aux_position not in aux_seen, 'cyclic_vernaux')
                    aux_seen.add(aux_position)
                    hash_value, flags, number, name_offset, next_aux = unpack('<IHHII', raw, aux_position)
                    name = text(strings, name_offset)
                    number &= 0x7fff
                    require(2 <= number < 0x8000 and number not in needs, 'duplicate_or_invalid_verneed_index')
                    require(hash_value == elf_hash(name), 'verneed_hash_name_mismatch')
                    needs[number] = {'name': name, 'provider': provider, 'flags': flags}
                    require((next_aux == 0) == (item == naux - 1), 'invalid_vernaux_chain_length')
                    aux_position += next_aux
                require((next_record == 0) == (record == section[7] - 1), 'invalid_verneed_chain_length')
                position += next_record
    imports, exports = [], []
    for symbol_index in range(symbol_count):
        offset, value, size, info, other, defined_in = struct.unpack_from('<IIIBBH', symbols, symbol_index * 16)
        name = text(strings, offset)
        if not name or info >> 4 not in (1, 2):
            continue
        visibility = other & 3
        version_id = (versions[symbol_index] & 0x7fff) if versions is not None else 1
        hidden_version = bool(versions[symbol_index] & 0x8000) if versions is not None else False
        definition = defined_in != 0
        if definition and version_id == 0:
            continue
        if visibility not in (0, 3) and definition:
            continue
        version_info = None
        if version_id > 1:
            version_info = (definitions if definition else needs).get(version_id)
            require(version_info is not None, 'undefined_symbol_version_index')
        record = {'name': name, 'binding': 'WEAK' if info >> 4 == 2 else 'GLOBAL',
                  'type': info & 15, 'visibility': visibility, 'size': size,
                  'version': version_info['name'] if version_info else None,
                  'version_hidden': hidden_version, 'version_index': version_id,
                  'version_flags': version_info['flags'] if version_info else None,
                  'version_provider': version_info.get('provider') if version_info else None}
        (exports if definition else imports).append(record)
    return dict(meta, imports=imports, exports=exports, dynamic_symbols_present=True)


def match(imported, exported):
    if imported['name'] != exported['name']:
        return None
    requested, offered = imported.get('version'), exported.get('version')
    if requested is None:
        if exported.get('version_hidden'):
            return 'hidden_nondefault_version'
        return 'unversioned_or_default_match'
    if requested == offered:
        return 'exact_version_match'
    if offered is None:
        return 'cm14_unversioned_provider_fallback_candidate'
    return 'version_mismatch'
