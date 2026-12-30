import inspect
import logging
import re
import os
import uuid
import tempfile
from pathlib import Path

log = logging.getLogger(__name__)


from archivist.config.settings import resolve_path

TOOLS = {}

TYPE_MAP = {
    int: "integer",
    float: "number",
    str: "string",
    bool: "boolean",
    list: "array",
    dict: "object",
}

def tool(fn):
    doc = inspect.getdoc(fn)
    if not doc:
        raise ValueError(f"Tool '{fn.__name__}' needs a docstring")

    properties, required = {}, []
    # Loop for every parameter in the function
    for name, param in inspect.signature(fn).parameters.items():
        json_type = TYPE_MAP.get(param.annotation) # Get the type of the parameter 
        if json_type is None:
            raise ValueError(f"Tool '{fn.__name__}': param '{name}' needs a supported type hint")
        properties[name] = {"type": json_type}
        if param.default is inspect.Parameter.empty:
            required.append(name)

    TOOLS[fn.__name__] = {
        "fn": fn,
        "schema": {
            "type": "function",
            "function": {
                "name": fn.__name__,
                "description": doc,
                "parameters": {
                    "type": "object",
                    "properties": properties,
                    "required": required,
                },
            },
        },
    }
    return fn

def get_tools():
    return [t["schema"] for t in TOOLS.values()]

def call_tool(name, args):
    if name not in TOOLS:
        log.warning("Unknown tool requested: %s", name)
        return f"Unknown tool: {name}"
    log.info("Calling tool %s", name)
    log.debug("Tool %s args: %r", name, args)
    try:
        result = str(TOOLS[name]["fn"](**args))
        log.debug("Tool %s returned %d chars", name, len(result))
        return result
    except Exception as e:
        log.warning("Tool %s failed: %s", name, e)
        return f"Error: {e}"

# -------- File/Folders ---------
# For now the agent can only access paths in this project (whitelist protection)
# PROJECT_ROOT


@tool
def read_file(relative_path: str, start_line: int, end_line: int) -> str:
    """
    Read a file and return the contents from start_line to end_line, inclusively.

    Use this when you need the text of a file on disk.  
    While you are continually reading the file (calling read_file() in succession) set the start_line to be the previous end_line, so that the overlapping characters do not overfill your context window.
    """
    full_path = resolve_path(relative_path)

    if full_path.is_dir():
        raise IsADirectoryError(f"Expected a file, got a directory: {relative_path}")

    if not full_path.exists():
        raise FileNotFoundError(f"File not found: {relative_path}")

    with open(full_path, encoding="utf-8", errors="replace") as f:
        lines = f.readlines()
        return "\n".join(lines[start_line-1:end_line])

@tool
def find_all_occurances_in_file(relative_path: str, substring:str) -> list[int]:
    """
    This will find all occurances of a substring inside of a file.  
    Which will then return a list of int of all locations (character-by-character) of that substring.

    Use this when you need to find a specific name, variable, function, etc. in a file without having to manually scan the entire file with read_file.
    """
    full_path = resolve_path(relative_path)

    if full_path.is_dir():
        raise IsADirectoryError(f"Expected a file, got a directory: {relative_path}")
    
    if not full_path.exists():
        raise FileNotFoundError(f"File not found: {relative_path}")

    with open(full_path, encoding="utf-8", errors="replace") as f:
        contents = f.read()

    positions = [match.start() for match in re.finditer(re.escape(substring), contents)]
    return positions


# @tool
def edit_file(relative_path:str, old_str:str, new_str:str) -> str:
    """
    Edit a file by replacing the old text with the new desired text.  
    old_str must match EXACTLY to a section of text in the file.  
    This will return True for success.  

    Use this when you need to edit a file, you must read the file first.
    """
    full_path = resolve_path(relative_path)

    if full_path.is_dir():
        raise IsADirectoryError(f"Expected a file, got a directory: {relative_path}")

    if not full_path.exists():
        raise FileNotFoundError(f"File not found: {relative_path}")


    with open(full_path, encoding="utf-8", errors="replace") as f:
        contents = f.read()
        if contents.count(old_str) == 0:
            raise ValueError("Lines being replaced does not occur in file.")
        elif contents.count(old_str) > 1:
            raise ValueError("Lines being replaced occurs more than once in the file.")
        
        new_contents = contents.replace(old_str, new_str, 1)

    temp_path = None

    try:
        with tempfile.NamedTemporaryFile(mode = "w", encoding="utf-8", 
            dir=full_path.parent, delete=False) as tmp:
            tmp.write(new_contents)
            temp_path = tmp.name

        os.replace(temp_path, full_path)

        idx = contents.find(old_str)
        start_line = contents[:idx].count("\n")
        old_count = len(old_str.splitlines())
        new_count = len(new_str.splitlines())

        return f"@@ -{start_line+1},{old_count} +{start_line+1},{new_count} @@"
    except BaseException:
        if temp_path is not None:
            Path(temp_path).unlink(missing_ok=True)
        raise


@tool
def ls(relative_path:str) -> list:
    """
    Get the files and folders in a directory. Similar to ls command

    Use this when you need to explore the contents of an unknown folder.
    """
    full_path = resolve_path(relative_path)

    return sorted(x.name for x in full_path.iterdir())

@tool
def add(a: float, b: float) -> float:
    """Add two numbers."""
    return a + b