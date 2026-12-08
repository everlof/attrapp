"""An lldb command for disassemble.py --refs: a function as the calls it makes, each with what it was handed.

    refs -[Class selector]        or a C function's name
    callers SELECTOR IMAGE        which functions of an image send that message (IMAGE as `image list` names it)

lldb names the selector of a message send but not its receiver: a class is loaded from a slot of the
image (adrp, ldr) and stays a number. This reads those slots in the live process and names what is in
them, so that `sharedInstance` becomes `FBProcessManager sharedInstance`. Strings and constants that a
call is handed are named the same way.
"""
import re

import lldb


def name_of(target, process, value):
    """What a pointer found in an image's slot points at: a class, a symbol, or nothing worth printing."""
    if value < 0x100000000:
        return None
    address = target.ResolveLoadAddress(value)
    symbol = address.GetSymbol()
    if symbol and symbol.IsValid() and symbol.GetStartAddress().GetLoadAddress(target) == value:
        return re.sub(r"^OBJC_CLASS_\$_", "class ", symbol.GetName() or "")
    section = address.GetSection()
    kind = section.GetName() if section and section.IsValid() else ""
    if kind in ("__objc_methname", "__cstring"):
        error = lldb.SBError()
        text = process.ReadCStringFromMemory(value, 200, error)
        return f'"{text}"' if error.Success() else None
    if kind == "__objc_data":                     # a class that has no symbol: its name is in its read-only data
        error = lldb.SBError()
        data = process.ReadPointerFromMemory(value + 32, error) & 0x7FFFFFFFFFF8
        name = process.ReadPointerFromMemory(data + 24, error) if error.Success() else 0
        text = process.ReadCStringFromMemory(name, 200, error) if error.Success() and name else None
        return f"class {text}" if text else None
    return None


def refs(debugger, command, result, internal_dict):
    target = debugger.GetSelectedTarget()
    process = target.GetProcess()
    wanted = command.strip().strip("'")
    found = target.FindFunctions(wanted, lldb.eFunctionNameTypeAuto)
    if found.GetSize() == 0:
        found = target.FindSymbols(wanted)
    if found.GetSize() == 0:
        result.AppendMessage(f"=== {wanted}\n   not found")
        return
    for context in found:
        symbol = context.GetSymbol()
        start = symbol.GetStartAddress().GetLoadAddress(target)
        result.AppendMessage(f"=== {symbol.GetName()}")
        pages = {}
        for instruction in symbol.GetInstructions(target):
            address = instruction.GetAddress().GetLoadAddress(target)
            mnemonic, operands, comment = instruction.GetMnemonic(target), instruction.GetOperands(target), instruction.GetComment(target) or ""
            offset = address - start
            said = None
            if mnemonic == "adrp":
                register, _, page = operands.partition(", ")
                try:
                    pages[register] = (address & ~0xFFF) + int(page, 0) * 4096
                except ValueError:
                    pages.pop(register, None)
                continue
            load = re.match(r"(x\d+), \[(x\d+)(?:, #(0x[0-9a-f]+|\d+))?\]$", operands) if mnemonic == "ldr" else None
            add = re.match(r"(x\d+), (x\d+), #(0x[0-9a-f]+|\d+)$", operands) if mnemonic == "add" else None
            if load and load.group(2) in pages:
                slot = pages.pop(load.group(2)) + int(load.group(3) or "0", 0)
                error = lldb.SBError()
                value = process.ReadPointerFromMemory(slot, error)
                said = name_of(target, process, value) if error.Success() else None
                if said is None and error.Success():
                    slot_symbol = target.ResolveLoadAddress(slot).GetSymbol()
                    said = slot_symbol.GetName() if slot_symbol and slot_symbol.IsValid() else None
                if said:
                    said = f"{load.group(1)} = {said}"
            elif add and add.group(2) in pages:
                where = pages.pop(add.group(2)) + int(add.group(3), 0)
                said = f"{add.group(1)} = {comment}" if comment else None
                if said is None:
                    named = name_of(target, process, where)
                    said = f"{add.group(1)} = {named}" if named else None
            elif mnemonic in ("bl", "b") and comment and not re.search(r"objc_(retain|release|autorelease|claimAutoreleased|unsafeClaim|storeStrong|destroyWeak|opt_self)|<\+\d+>$", comment):
                said = f"{mnemonic} {comment.replace('symbol stub for: ', '')}"
            elif mnemonic in ("blr", "blraaz"):
                said = f"{mnemonic} {operands}   (a block or a function pointer)"
            elif mnemonic.startswith(("cb", "tb")) or mnemonic == "ret":
                said = f"{mnemonic} {operands} {comment}".rstrip()
            if said:
                result.AppendMessage(f"   +{offset:5d} {said}"[:200])


def callers(debugger, command, result, internal_dict):
    """Every function of an image that sends a message: the debugger has no index of this, so each is read."""
    target = debugger.GetSelectedTarget()
    selector, _, image = command.strip().partition(" ")
    module = next((m for m in target.module_iter() if m.GetFileSpec().GetFilename() == image.strip()), None)
    if module is None:
        result.AppendMessage(f"=== callers {command}\n   no image called {image.strip()} is loaded")
        return
    wanted, found = f"objc_msgSend${selector}", []
    for symbol in module:
        if symbol.GetType() != lldb.eSymbolTypeCode or (symbol.GetName() or "").startswith("objc_msgSend$"):
            continue
        for instruction in symbol.GetInstructions(target):
            if instruction.GetMnemonic(target) in ("bl", "b") and (instruction.GetComment(target) or "").endswith(wanted):
                found.append(symbol.GetName())
                break
    result.AppendMessage(f"=== callers of {selector} in {image.strip()}: {len(found)}\n" + "\n".join(f"   {name}" for name in found))


def __lldb_init_module(debugger, internal_dict):
    debugger.HandleCommand("command script add -f lldb_refs.refs refs")
    debugger.HandleCommand("command script add -f lldb_refs.callers callers")
